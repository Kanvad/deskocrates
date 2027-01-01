"""Unit tests for QuoteOrchestrator, SQLite Rolling Pool, QualityGate retries, and fallback."""

from __future__ import annotations

import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from core.models import AppConfig, ContextSnapshot, QuoteResult
from core.orchestrator import QuoteOrchestrator
from core.providers.base import ProviderError, QuoteProvider
from core.storage import Storage


class _StubProvider(QuoteProvider):
    name = "stub_ai"

    def __init__(self, responses: list[str | Exception]) -> None:
        self.responses = list(responses)
        self.calls = 0
        self.seen_contexts: list[ContextSnapshot] = []

    def generate(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        del retry_hint, cancel_event
        self.calls += 1
        self.seen_contexts.append(context)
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


class TestOrchestratorAndRollingPool(unittest.TestCase):
    def test_generate_next_pops_from_pool_or_falls_back_in_0ms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            stub = _StubProvider(
                [
                    "Giữa buổi chiều là lúc đầu óc chạy chế độ tiết kiệm điện nhưng tay vẫn giả vờ gõ phím rất đều.",
                    "Màn hình sáng trưng trước mặt còn tâm trí thì đang gửi đơn xin nghỉ phép đến tận cuối ngày.",
                ]
            )
            orch = QuoteOrchestrator(
                storage=storage,
                ai_provider_factory=lambda _cfg: stub,
                model_fingerprint_fn=lambda _cfg: "fp-v2",
            )
            cfg = AppConfig(source_mode="llama_cpp", pool_target_per_slot=2)
            t0 = datetime(2027, 1, 1, 15, 0)

            # Empty pool -> instant offline fallback, never blocks on AI provider
            empty_q = orch.generate_next(config=cfg, now=t0)
            self.assertEqual(empty_q.source, "offline_arc")
            self.assertEqual(empty_q.fallback_reason, "pool_empty_refilling")
            self.assertEqual(stub.calls, 0)

            # Refill afternoon slot -> stores 2 quotes in pool
            added, err = orch.refill_pool_slot(config=cfg, time_slot="afternoon", now=t0, target=2)
            self.assertEqual(added, 2)
            self.assertIsNone(err)
            self.assertEqual(orch.get_pool_status(cfg, now=t0)["afternoon"], 2)

            # Second generated quote chained off first pooled quote in same slot
            self.assertEqual(len(stub.seen_contexts), 2)
            self.assertEqual(
                stub.seen_contexts[1].recent_quotes,
                ("Giữa buổi chiều là lúc đầu óc chạy chế độ tiết kiệm điện nhưng tay vẫn giả vờ gõ phím rất đều.",),
            )

            # Next delivery pops FIFO from pool in 0ms without calling AI provider again
            t1 = datetime(2027, 1, 1, 15, 30)
            popped = orch.generate_next(config=cfg, now=t1)
            self.assertEqual(popped.source, "stub_ai")
            self.assertIsNone(popped.fallback_reason)
            self.assertEqual(popped.created_at, "2027-01-01T15:30:00")
            self.assertIn("tiết kiệm điện", popped.text)
            self.assertEqual(stub.calls, 2)
            self.assertEqual(orch.get_pool_status(cfg, now=t1)["afternoon"], 1)

    def test_refill_retries_cliche_and_persists_partial_progress_before_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            stub = _StubProvider(
                [
                    "Cuộc sống là một hành trình dài nên hãy cố lên đừng bỏ cuộc nhé bạn ơi.",
                    "Đầu buổi sáng mở năm tab tài liệu lấy khí thế rồi quay sang lau lại bàn phím rất kỹ.",
                    ProviderError("llama_timeout: quá 75s"),
                ]
            )
            orch = QuoteOrchestrator(
                storage=storage,
                ai_provider_factory=lambda _cfg: stub,
                model_fingerprint_fn=lambda _cfg: "fp-v2",
            )
            cfg = AppConfig(source_mode="llama_cpp", pool_target_per_slot=3)
            now = datetime(2027, 1, 1, 9, 10)
            added, err = orch.refill_pool_slot(config=cfg, time_slot="morning", now=now, target=3)
            self.assertEqual(added, 1)
            self.assertIn("llama_timeout", err or "")
            self.assertEqual(orch.get_pool_status(cfg, now=now)["morning"], 1)

    def test_missing_model_fingerprint_falls_back_immediately(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            orch = QuoteOrchestrator(
                storage=storage,
                model_fingerprint_fn=lambda _cfg: None,
            )
            cfg = AppConfig(source_mode="llama_cpp")
            quote = orch.generate_next(config=cfg, now=datetime(2027, 1, 1, 9, 30))
            self.assertEqual(quote.source, "offline_arc")
            self.assertEqual(quote.fallback_reason, "gguf_model_missing")
            self.assertIsNone(orch.select_slot_to_refill(cfg, now=datetime(2027, 1, 1, 9, 30)))

    def test_pool_prune_respects_7_day_ttl_and_model_fingerprint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            now = datetime(2027, 1, 15, 10, 0)
            fresh = QuoteResult(
                text="Đầu buổi sáng mở bảng kế hoạch dài ba trang rồi ngồi nhìn con trỏ chuột nhấp nháy.",
                time_slot="morning",
                notification_title="Triết lý buổi sáng",
                source="llama_cpp:v2.gguf",
                created_at=(now - timedelta(days=3)).isoformat(timespec="seconds"),
            )
            expired = QuoteResult(
                text="Câu cũ hơn bảy ngày cần được tự động dọn khỏi kho dự trữ khi nạp mới.",
                time_slot="morning",
                notification_title="Triết lý buổi sáng",
                source="llama_cpp:v2.gguf",
                created_at=(now - timedelta(days=8)).isoformat(timespec="seconds"),
            )
            old_model = QuoteResult(
                text="Câu sinh ra từ phiên bản model cũ cần bị loại khi người dùng đổi tệp GGUF.",
                time_slot="morning",
                notification_title="Triết lý buổi sáng",
                source="llama_cpp:v1.gguf",
                created_at=(now - timedelta(hours=2)).isoformat(timespec="seconds"),
            )
            storage.add_pool_quote(fresh, model_fingerprint="fp-v2")
            storage.add_pool_quote(expired, model_fingerprint="fp-v2")
            storage.add_pool_quote(old_model, model_fingerprint="fp-v1")

            # Counts only include fresh rows matching active fingerprint
            counts = storage.get_pool_counts(model_fingerprint="fp-v2", now=now, max_age_days=7)
            self.assertEqual(counts["morning"], 1)

            # Prune deletes both expired (>7d) and stale-fingerprint rows
            removed = storage.prune_pool(active_fingerprint="fp-v2", now=now, max_age_days=7)
            self.assertEqual(removed, 2)

            # Pop returns only the surviving fresh quote
            popped = storage.pop_pool_quote("morning", "fp-v2", now=now, max_age_days=7)
            self.assertIsNotNone(popped)
            assert popped is not None
            self.assertIn("nhấp nháy", popped.text)
            self.assertIsNone(storage.pop_pool_quote("morning", "fp-v2", now=now, max_age_days=7))

    def test_select_slot_to_refill_prioritizes_current_then_next(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            orch = QuoteOrchestrator(
                storage=storage,
                model_fingerprint_fn=lambda _cfg: "fp-v2",
            )
            cfg = AppConfig(source_mode="llama_cpp", pool_target_per_slot=5, pool_low_watermark=2)
            now = datetime(2027, 1, 1, 9, 0)  # morning -> next is noon

            # All empty -> current slot (morning) first
            self.assertEqual(orch.select_slot_to_refill(cfg, now=now), "morning")

            # Add 2 morning quotes (>= low_watermark) -> next slot (noon) is < 2 so noon wins
            for i in range(2):
                storage.add_pool_quote(
                    QuoteResult(
                        text=f"Câu buổi sáng số {i} dài vừa đủ để lưu vào kho dự trữ.",
                        time_slot="morning",
                        notification_title="Triết lý buổi sáng",
                        source="llama_cpp:v2.gguf",
                        created_at=now.isoformat(timespec="seconds"),
                    ),
                    model_fingerprint="fp-v2",
                )
            self.assertEqual(orch.select_slot_to_refill(cfg, now=now), "noon")

            # Bring noon, afternoon, evening up to 2 -> current slot (morning < target 5) wins
            for slot in ("noon", "afternoon", "evening"):
                for i in range(2):
                    storage.add_pool_quote(
                        QuoteResult(
                            text=f"Câu dự trữ {slot} số {i} dài vừa đủ cho bài kiểm tra.",
                            time_slot=slot,
                            notification_title="Triết lý",
                            source="llama_cpp:v2.gguf",
                            created_at=now.isoformat(timespec="seconds"),
                        ),
                        model_fingerprint="fp-v2",
                    )
            self.assertEqual(orch.select_slot_to_refill(cfg, now=now), "morning")

    def test_favorite_toggle_persists_in_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            orch = QuoteOrchestrator(storage=storage)
            quote = orch.generate_next(
                config=AppConfig(source_mode="offline"),
                now=datetime(2026, 12, 31, 20, 0),
            )
            assert quote.record_id is not None
            self.assertTrue(storage.toggle_favorite(quote.record_id))
            favs = storage.get_recent_quotes(favorites_only=True)
            self.assertEqual(len(favs), 1)
            self.assertEqual(favs[0].record_id, quote.record_id)


if __name__ == "__main__":
    unittest.main()
