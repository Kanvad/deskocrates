"""Orchestrates context building, provider selection, QualityGate, fallback, and persistence."""

from __future__ import annotations

from datetime import datetime
import threading
from typing import Callable

from core.arc_engine import ArcEngine
from core.context import build_context
from core.models import AppConfig, ContextSnapshot, QuoteResult
from core.providers.base import ProviderError, QuoteProvider
from core.providers.offline_arc import OfflineArcProvider
from core.quality_gate import QualityGate
from core.storage import Storage


class QuoteOrchestrator:
    """Generates coherent, quality-checked quotes and persists history."""

    def __init__(
        self,
        storage: Storage,
        arc_engine: ArcEngine | None = None,
        quality_gate: QualityGate | None = None,
        ai_provider_factory: Callable[[AppConfig], QuoteProvider | None] | None = None,
        session_start: datetime | None = None,
    ) -> None:
        self.storage = storage
        self.arc_engine = arc_engine or ArcEngine(storage)
        self.offline_provider = OfflineArcProvider(self.arc_engine)
        self.quality_gate = quality_gate or QualityGate()
        self.ai_provider_factory = ai_provider_factory
        self.session_start = session_start or datetime.now()
        self._last_activity_at: datetime = self.session_start

    def _refresh_session_start(self, now: datetime) -> None:
        """Reset session timer on a new calendar day or after a >4h sleep/idle gap."""
        gap_seconds = (now - self._last_activity_at).total_seconds()
        if now.date() != self.session_start.date() or gap_seconds > 4 * 3600:
            self.session_start = now
        self._last_activity_at = now

    def build_current_context(self, now: datetime | None = None) -> ContextSnapshot:
        ts = now or datetime.now()
        self._refresh_session_start(ts)
        recent_records = self.storage.get_recent_quotes(limit=30)
        recent_texts = [r.text for r in recent_records]
        today_count = self.storage.get_today_count(ts)
        return build_context(
            now=ts,
            session_start=self.session_start,
            today_count=today_count,
            recent_quotes=recent_texts,
        )

    def _try_ai_provider(
        self,
        provider: QuoteProvider,
        context: ContextSnapshot,
        max_attempts: int = 2,
        cancel_event: threading.Event | None = None,
    ) -> tuple[QuoteResult | None, str | None]:
        retry_hint: str | None = None
        last_error: str | None = None

        for _ in range(max_attempts):
            if cancel_event is not None and cancel_event.is_set():
                return None, "cancelled"
            try:
                candidate = provider.generate(
                    context,
                    retry_hint=retry_hint,
                    cancel_event=cancel_event,
                )
            except ProviderError as exc:
                return None, str(exc)
            except Exception as exc:  # noqa: BLE001
                return None, f"{provider.name}: {exc}"

            verdict = self.quality_gate.check(
                candidate.text,
                recent_quotes=context.recent_quotes,
            )
            if verdict.passed:
                candidate.text = verdict.cleaned_text
                return candidate, None

            last_error = f"quality_gate({', '.join(verdict.reasons)})"
            retry_hint = (
                f"Câu vừa rồi không đạt ({', '.join(verdict.reasons)}). "
                "Hãy viết ngắn gọn 15-35 từ, không sáo rỗng và không lặp ý cũ"
            )

        return None, last_error

    def generate_next(
        self,
        config: AppConfig | None = None,
        now: datetime | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        cfg = config or self.storage.load_config()
        ts = now or datetime.now()
        context = self.build_current_context(ts)

        result: QuoteResult | None = None
        fallback_reason: str | None = None

        if cfg.source_mode != "offline" and self.ai_provider_factory is not None:
            ai_provider = self.ai_provider_factory(cfg)
            if ai_provider is not None:
                result, fallback_reason = self._try_ai_provider(
                    ai_provider,
                    context,
                    cancel_event=cancel_event,
                )
            else:
                fallback_reason = f"provider_unavailable({cfg.source_mode})"

        if result is None:
            result = self.offline_provider.generate(context)
            if fallback_reason:
                result.fallback_reason = fallback_reason

        return self.storage.save_quote(result)

    def prefetch_ai_candidate(
        self,
        config: AppConfig | None = None,
        now: datetime | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult | None:
        """Pre-generate and validate one AI quote in the background without saving to DB.

        Returns None for offline mode or on provider failure so history and offline
        arc state are never mutated until a quote is actually delivered.
        """
        cfg = config or self.storage.load_config()
        if cfg.source_mode == "offline" or self.ai_provider_factory is None:
            return None
        if cancel_event is not None and cancel_event.is_set():
            return None

        ai_provider = self.ai_provider_factory(cfg)
        if ai_provider is None:
            return None

        ts = now or datetime.now()
        context = self.build_current_context(ts)
        candidate, _ = self._try_ai_provider(
            ai_provider,
            context,
            cancel_event=cancel_event,
        )
        return candidate

    def commit_prefetched_quote(
        self,
        quote: QuoteResult,
        now: datetime | None = None,
    ) -> QuoteResult:
        """Persist a previously prefetched quote using its actual delivery timestamp."""
        ts = now or datetime.now()
        quote.created_at = ts.isoformat(timespec="seconds")
        return self.storage.save_quote(quote)
