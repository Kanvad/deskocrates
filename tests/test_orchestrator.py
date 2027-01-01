"""Unit tests for QuoteOrchestrator, QualityGate retries, Ollama payload, and fallback."""

from __future__ import annotations

import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path

from core.context import build_context
from core.models import AppConfig, ContextSnapshot, QuoteResult
from core.orchestrator import QuoteOrchestrator
from core.providers.base import ProviderError, QuoteProvider
from core.providers.ollama import OllamaProvider
from core.storage import Storage


class _StubProvider(QuoteProvider):
    name = "stub_ai"

    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = list(responses)
        self.calls = 0

    def generate(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        del retry_hint, cancel_event
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return QuoteResult(
            text=item,
            time_slot=context.time_slot,
            notification_title=context.voice.notification_title,
            source="stub_ai",
            created_at=context.timestamp.isoformat(timespec="seconds"),
        )


class TestOrchestrator(unittest.TestCase):
    def test_ollama_payload_includes_keep_alive(self) -> None:
        provider = OllamaProvider(model="deskocrates", keep_alive="10s")
        now = datetime(2026, 12, 31, 15, 0)
        ctx = build_context(now=now, session_start=now, today_count=1, recent_quotes=["Câu trước đó."])
        payload = provider.build_payload(ctx)
        self.assertEqual(payload["model"], "deskocrates")
        self.assertEqual(payload["keep_alive"], "10s")
        self.assertFalse(payload["stream"])
        options = payload["options"]
        self.assertIsInstance(options, dict)
        self.assertEqual(options["num_ctx"], 512)
        self.assertEqual(options["num_predict"], 80)
        self.assertEqual(options["stop"], ["\n"])

    def test_hybrid_retries_cliche_then_accepts_good_quote(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            stub = _StubProvider(
                [
                    "Cuộc sống là một hành trình dài nên hãy cố lên đừng bỏ cuộc nhé bạn ơi.",
                    "Ba giờ chiều là lúc đầu óc chạy chế độ tiết kiệm điện nhưng tay vẫn giả vờ gõ phím rất đều.",
                ]
            )
            orch = QuoteOrchestrator(
                storage=storage,
                ai_provider_factory=lambda _cfg: stub,
            )
            cfg = AppConfig(source_mode="ollama")
            quote = orch.generate_next(config=cfg, now=datetime(2026, 12, 31, 15, 10))
            self.assertEqual(stub.calls, 2)
            self.assertEqual(quote.source, "stub_ai")
            self.assertIsNone(quote.fallback_reason)
            self.assertIsNotNone(quote.record_id)

    def test_hybrid_falls_back_to_offline_on_provider_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            stub = _StubProvider([ProviderError("ollama_unreachable")])
            orch = QuoteOrchestrator(
                storage=storage,
                ai_provider_factory=lambda _cfg: stub,
            )
            cfg = AppConfig(source_mode="ollama")
            quote = orch.generate_next(config=cfg, now=datetime(2026, 12, 31, 9, 30))
            self.assertEqual(quote.source, "offline_arc")
            self.assertEqual(quote.fallback_reason, "ollama_unreachable")
            self.assertEqual(quote.time_slot, "morning")
            self.assertEqual(len(storage.get_recent_quotes()), 1)

    def test_favorite_toggle_persists_in_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            orch = QuoteOrchestrator(storage=storage)
            quote = orch.generate_next(config=AppConfig(source_mode="offline"), now=datetime(2026, 12, 31, 20, 0))
            assert quote.record_id is not None
            self.assertTrue(storage.toggle_favorite(quote.record_id))
            favs = storage.get_recent_quotes(favorites_only=True)
            self.assertEqual(len(favs), 1)
            self.assertEqual(favs[0].record_id, quote.record_id)

    def test_prefetch_does_not_mutate_db_until_committed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            stub = _StubProvider(
                [
                    "Chín giờ sáng mở năm tab tài liệu để lấy khí thế rồi quay sang lau lại bàn phím rất kỹ."
                ]
            )
            orch = QuoteOrchestrator(
                storage=storage,
                ai_provider_factory=lambda _cfg: stub,
            )
            # Offline mode never prefetches
            self.assertIsNone(
                orch.prefetch_ai_candidate(
                    config=AppConfig(source_mode="offline"),
                    now=datetime(2027, 1, 1, 9, 0),
                )
            )
            self.assertEqual(len(storage.get_recent_quotes()), 0)

            candidate = orch.prefetch_ai_candidate(
                config=AppConfig(source_mode="llama_cpp"),
                now=datetime(2027, 1, 1, 9, 0),
            )
            self.assertIsNotNone(candidate)
            assert candidate is not None
            self.assertIsNone(candidate.record_id)
            self.assertEqual(len(storage.get_recent_quotes()), 0)

            delivery_time = datetime(2027, 1, 1, 9, 30)
            saved = orch.commit_prefetched_quote(candidate, now=delivery_time)
            self.assertIsNotNone(saved.record_id)
            self.assertEqual(saved.created_at, "2027-01-01T09:30:00")
            self.assertEqual(len(storage.get_recent_quotes()), 1)


if __name__ == "__main__":
    unittest.main()
