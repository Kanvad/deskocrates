"""Unit tests for the multi-beat ArcEngine and curated Vietnamese arc dataset."""

from __future__ import annotations

import random
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from core.arc_engine import ArcEngine, load_arcs
from core.context import TIME_SLOTS
from core.quality_gate import QualityGate
from core.storage import Storage


class TestArcEngine(unittest.TestCase):
    def test_default_dataset_integrity_and_quality(self) -> None:
        arcs = load_arcs()
        self.assertGreaterEqual(len(arcs), 100)
        slots_count = {slot: 0 for slot in TIME_SLOTS}
        gate = QualityGate()
        seen_texts: list[str] = []

        for arc in arcs:
            self.assertIn(arc.time_slot, slots_count)
            slots_count[arc.time_slot] += 1
            self.assertGreaterEqual(len(arc.beats), 3)
            for beat in arc.beats:
                verdict = gate.check(beat, recent_quotes=seen_texts)
                self.assertTrue(
                    verdict.passed,
                    f"Arc {arc.id} beat failed quality gate ({verdict.reasons}): {beat}",
                )
                seen_texts.append(verdict.cleaned_text)

        for slot, count in slots_count.items():
            self.assertGreaterEqual(count, 20, f"Time slot {slot} has fewer than 20 arcs")

    def test_arc_progression_and_slot_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            engine = ArcEngine(storage=storage, rng=random.Random(42))
            t0 = datetime(2026, 12, 31, 9, 0)

            q1 = engine.next_quote("morning", t0)
            q2 = engine.next_quote("morning", t0 + timedelta(minutes=30))
            q3 = engine.next_quote("morning", t0 + timedelta(minutes=60))
            q4 = engine.next_quote("morning", t0 + timedelta(minutes=90))

            # All 4 beats belong to the same morning arc in sequence
            self.assertEqual(q1.arc_id, q2.arc_id)
            self.assertEqual(q2.arc_id, q3.arc_id)
            self.assertEqual(q3.arc_id, q4.arc_id)
            self.assertEqual([q1.beat_index, q2.beat_index, q3.beat_index, q4.beat_index], [1, 2, 3, 4])

            # 5th morning quote must move to a different morning arc
            q5 = engine.next_quote("morning", t0 + timedelta(minutes=120))
            self.assertNotEqual(q5.arc_id, q1.arc_id)
            self.assertEqual(q5.beat_index, 1)

            # Switching to afternoon immediately starts an afternoon arc
            q6 = engine.next_quote("afternoon", datetime(2026, 12, 31, 15, 0))
            self.assertEqual(q6.time_slot, "afternoon")
            self.assertEqual(q6.beat_index, 1)
            self.assertEqual(q6.notification_title, "Triết lý buổi chiều")


if __name__ == "__main__":
    unittest.main()
