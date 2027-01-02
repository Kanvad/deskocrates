"""Orchestrates context building, Rolling Pool AI refills, QualityGate, and fallback."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Callable, Sequence

from core.arc_engine import ArcEngine
from core.context import (
    TIME_SLOTS,
    build_context,
    next_time_slot,
    resolve_time_slot,
    select_topic_hint,
)
from core.models import AppConfig, ContextSnapshot, QuoteResult
from core.providers.base import ProviderError, QuoteProvider
from core.providers.llama_cpp import resolve_active_model_fingerprint
from core.providers.offline_arc import OfflineArcProvider
from core.quality_gate import QualityGate
from core.storage import Storage

logger = logging.getLogger(__name__)

POOL_MAX_AGE_DAYS = 7
MAX_AI_THREAD_LEN = 3
RECENT_HINT_HISTORY_SIZE = 8


class QuoteOrchestrator:
    """Delivers 0ms quotes from Offline Arcs or SQLite Rolling Pool and refills pool in background."""

    def __init__(
        self,
        storage: Storage,
        arc_engine: ArcEngine | None = None,
        quality_gate: QualityGate | None = None,
        ai_provider_factory: Callable[[AppConfig], QuoteProvider | None] | None = None,
        model_fingerprint_fn: Callable[[AppConfig], str | None] | None = None,
        max_ai_thread_len: int = MAX_AI_THREAD_LEN,
    ) -> None:
        self.storage = storage
        self.arc_engine = arc_engine or ArcEngine(storage)
        self.offline_provider = OfflineArcProvider(self.arc_engine)
        self.quality_gate = quality_gate or QualityGate()
        self.ai_provider_factory = ai_provider_factory
        self._model_fingerprint_fn = model_fingerprint_fn
        self.max_ai_thread_len = max(1, int(max_ai_thread_len))
        self._slot_thread_lengths: dict[str, int] = {}
        self._recent_topic_hints: dict[str, list[str]] = {}

    def get_active_model_fingerprint(self, config: AppConfig) -> str | None:
        if self._model_fingerprint_fn is not None:
            return self._model_fingerprint_fn(config)
        return resolve_active_model_fingerprint(config.gguf_model_path)

    def build_current_context(
        self,
        now: datetime | None = None,
        time_slot: str | None = None,
    ) -> ContextSnapshot:
        ts = now or datetime.now()
        recent_records = self.storage.get_recent_quotes(limit=30)
        recent_texts = [r.text for r in recent_records]
        return build_context(
            now=ts,
            recent_quotes=recent_texts,
            time_slot=time_slot,
        )

    def _try_ai_provider(
        self,
        provider: QuoteProvider,
        context: ContextSnapshot,
        dedup_quotes: Sequence[str] | None = None,
        max_attempts: int = 2,
        cancel_event: threading.Event | None = None,
    ) -> tuple[QuoteResult | None, str | None]:
        retry_hint: str | None = None
        last_error: str | None = None
        comparison_pool = dedup_quotes if dedup_quotes is not None else context.recent_quotes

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
            except Exception as exc:  # noqa: BLE001 - unknown provider failure must not crash the app
                logger.exception("Provider %s failed unexpectedly", provider.name)
                return None, f"{provider.name}: {exc}"

            verdict = self.quality_gate.check(
                candidate.text,
                recent_quotes=comparison_pool,
            )
            if verdict.passed:
                candidate.text = verdict.cleaned_text
                return candidate, None

            last_error = f"quality_gate({', '.join(verdict.reasons)})"
            extra_rules: list[str] = []
            if any(
                r.startswith(("fixed_weekday:", "fixed_clock_time:"))
                for r in verdict.reasons
            ):
                extra_rules.append("không nhắc thứ trong tuần hay mốc giờ cụ thể")
            overused_motifs = [
                r.split(":", 1)[1]
                for r in verdict.reasons
                if r.startswith("overused_motif:")
            ]
            if overused_motifs:
                extra_rules.append(f"tránh nhắc lại hình ảnh '{overused_motifs[0]}'")
            extra_rule = f", {', '.join(extra_rules)}" if extra_rules else ""
            retry_hint = (
                f"Câu vừa rồi không đạt ({', '.join(verdict.reasons)}). "
                f"Hãy viết ngắn gọn 15-35 từ, không sáo rỗng, không lặp ý cũ{extra_rule}"
            )

        return None, last_error

    def generate_next(
        self,
        config: AppConfig | None = None,
        now: datetime | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        """Deliver the next quote in 0ms from Rolling Pool (AI mode) or OfflineArcProvider."""
        del cancel_event
        cfg = config or self.storage.load_config()
        ts = now or datetime.now()
        context = self.build_current_context(ts)

        result: QuoteResult | None = None
        fallback_reason: str | None = None

        if cfg.source_mode == "llama_cpp":
            fp = self.get_active_model_fingerprint(cfg)
            if fp is None:
                fallback_reason = "gguf_model_missing"
            else:
                pooled = self.storage.pop_pool_quote(
                    time_slot=context.time_slot,
                    model_fingerprint=fp,
                    now=ts,
                    max_age_days=POOL_MAX_AGE_DAYS,
                )
                if pooled is not None:
                    result = pooled
                else:
                    fallback_reason = "pool_empty_refilling"

        if result is None:
            result = self.offline_provider.generate(context)
            if fallback_reason:
                result.fallback_reason = fallback_reason

        return self.storage.save_quote(result)

    def get_pool_status(
        self,
        config: AppConfig | None = None,
        now: datetime | None = None,
    ) -> dict[str, int]:
        """Return unconsumed Rolling Pool counts per time slot for the active GGUF model."""
        cfg = config or self.storage.load_config()
        ts = now or datetime.now()
        fp = self.get_active_model_fingerprint(cfg)
        if fp is None:
            return {slot: 0 for slot in TIME_SLOTS}
        return self.storage.get_pool_counts(
            model_fingerprint=fp,
            now=ts,
            max_age_days=POOL_MAX_AGE_DAYS,
        )

    def select_slot_to_refill(
        self,
        config: AppConfig | None = None,
        now: datetime | None = None,
        force_full: bool = False,
    ) -> str | None:
        """Select the highest-priority time slot needing pool refill, or None if topped up.

        Priority:
        1. Current slot < low_watermark
        2. Next slot < low_watermark
        3. Any remaining slot < low_watermark
        4. Current slot < target (if below target, or when force_full=True)
        5. Next slot < target
        6. Any remaining slot < target
        """
        cfg = config or self.storage.load_config()
        if cfg.source_mode != "llama_cpp":
            return None
        fp = self.get_active_model_fingerprint(cfg)
        if fp is None:
            return None

        ts = now or datetime.now()
        counts = self.storage.get_pool_counts(
            model_fingerprint=fp,
            now=ts,
            max_age_days=POOL_MAX_AGE_DAYS,
        )
        current_slot = resolve_time_slot(ts)
        ordered_slots: list[str] = [current_slot]
        cursor = current_slot
        for _ in range(len(TIME_SLOTS) - 1):
            cursor = next_time_slot(cursor)
            ordered_slots.append(cursor)

        low = cfg.pool_low_watermark
        target = cfg.pool_target_per_slot

        if not force_full:
            for slot in ordered_slots:
                if counts.get(slot, 0) < low:
                    return slot
            # If all slots are >= low_watermark, still top up current & next if below target
            for slot in ordered_slots[:2]:
                if counts.get(slot, 0) < target:
                    return slot
            return None

        for slot in ordered_slots:
            if counts.get(slot, 0) < target:
                return slot
        return None

    def refill_pool_slot(
        self,
        config: AppConfig | None = None,
        time_slot: str | None = None,
        now: datetime | None = None,
        target: int | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[int, str | None]:
        """Generate and persist AI quotes for time_slot up to target.

        Each quote passing QualityGate is saved immediately so partial progress is
        preserved if cancelled midway.
        """
        cfg = config or self.storage.load_config()
        if cfg.source_mode != "llama_cpp" or self.ai_provider_factory is None:
            return 0, "offline_mode"
        if cancel_event is not None and cancel_event.is_set():
            return 0, "cancelled"

        fp = self.get_active_model_fingerprint(cfg)
        if fp is None:
            return 0, "gguf_model_missing"

        ts = now or datetime.now()
        slot = time_slot if time_slot in TIME_SLOTS else resolve_time_slot(ts)
        self.storage.prune_pool(
            active_fingerprint=fp,
            now=ts,
            max_age_days=POOL_MAX_AGE_DAYS,
        )

        desired = max(1, target if target is not None else cfg.pool_target_per_slot)
        counts = self.storage.get_pool_counts(
            model_fingerprint=fp,
            now=ts,
            max_age_days=POOL_MAX_AGE_DAYS,
        )
        needed = max(0, desired - counts.get(slot, 0))
        if needed == 0:
            return 0, None

        ai_provider = self.ai_provider_factory(cfg)
        if ai_provider is None:
            return 0, "provider_unavailable"

        recent_records = self.storage.get_recent_quotes(limit=30)
        recent_history = [r.text for r in recent_records]
        slot_pool_texts = self.storage.get_pool_texts(
            time_slot=slot,
            model_fingerprint=fp,
            limit=30,
        )
        all_pool_texts = self.storage.get_pool_texts(
            model_fingerprint=fp,
            limit=60,
        )

        added = 0
        for _ in range(needed):
            if cancel_event is not None and cancel_event.is_set():
                return added, "cancelled"

            # Keep AI threads bounded to mini-arcs (opening + up to max_ai_thread_len - 1
            # continuations) so the model does not drift into endless continuation loops.
            streak = self._slot_thread_lengths.get(slot)
            if streak is None:
                if slot_pool_texts:
                    streak = len(slot_pool_texts) % self.max_ai_thread_len
                elif recent_records and recent_records[0].time_slot == slot:
                    streak = 1
                else:
                    streak = 0

            thread_anchor: list[str] = []
            topic_hint: str | None = None
            should_continue = 0 < streak < self.max_ai_thread_len
            if should_continue:
                if slot_pool_texts:
                    thread_anchor = [slot_pool_texts[0]]
                elif recent_records and recent_records[0].time_slot == slot:
                    thread_anchor = [recent_records[0].text]

            if not thread_anchor:
                recent_hints = self._recent_topic_hints.get(slot, [])
                topic_hint = select_topic_hint(
                    time_slot=slot,
                    recent_quotes=slot_pool_texts[:6] + recent_history[:6],
                    recent_hints=recent_hints,
                )

            context = build_context(
                now=ts,
                recent_quotes=thread_anchor,
                time_slot=slot,
                topic_hint=topic_hint,
            )
            # Order same-slot pool & recent history first so motif cooldown inspects
            # the freshest quotes in this slot before older cross-slot entries.
            seen_dedup: set[str] = set()
            dedup_quotes: list[str] = []
            for quote_text in (*slot_pool_texts, *recent_history, *all_pool_texts):
                if quote_text and quote_text not in seen_dedup:
                    seen_dedup.add(quote_text)
                    dedup_quotes.append(quote_text)

            candidate, err = self._try_ai_provider(
                ai_provider,
                context,
                dedup_quotes=dedup_quotes,
                cancel_event=cancel_event,
            )
            if candidate is None:
                return added, err

            self.storage.add_pool_quote(candidate, model_fingerprint=fp)
            slot_pool_texts.insert(0, candidate.text)
            all_pool_texts.insert(0, candidate.text)
            self._slot_thread_lengths[slot] = (streak + 1) if thread_anchor else 1
            if topic_hint is not None:
                history_hints = self._recent_topic_hints.setdefault(slot, [])
                history_hints.append(topic_hint)
                if len(history_hints) > RECENT_HINT_HISTORY_SIZE:
                    del history_hints[:-RECENT_HINT_HISTORY_SIZE]
            added += 1

        return added, None
