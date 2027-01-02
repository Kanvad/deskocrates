"""Unit tests for context collection, voice mapping, and quiet hours."""

from __future__ import annotations

import unittest
from datetime import datetime

from core.context import (
    SLOT_TOPIC_HINTS,
    TIME_SLOTS,
    VOICE_PROFILES,
    build_context,
    is_in_quiet_hours,
    next_time_slot,
    resolve_time_slot,
    select_topic_hint,
)
from core.models import AppConfig


class TestContext(unittest.TestCase):
    def test_resolve_time_slots_cover_full_day(self) -> None:
        self.assertEqual(TIME_SLOTS, ("morning", "noon", "afternoon", "evening"))
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 5, 0)), "morning")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 10, 59)), "morning")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 11, 0)), "noon")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 13, 45)), "noon")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 14, 0)), "afternoon")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 17, 59)), "afternoon")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 18, 0)), "evening")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 22, 0)), "evening")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 2, 15)), "evening")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 4, 59)), "evening")

    def test_next_time_slot_cycles_four_slots(self) -> None:
        self.assertEqual(next_time_slot("morning"), "noon")
        self.assertEqual(next_time_slot("noon"), "afternoon")
        self.assertEqual(next_time_slot("afternoon"), "evening")
        self.assertEqual(next_time_slot("evening"), "morning")

    def test_voice_profiles_distinct_per_slot(self) -> None:
        self.assertEqual(set(VOICE_PROFILES.keys()), set(TIME_SLOTS))
        tones = {p.tone_summary for p in VOICE_PROFILES.values()}
        self.assertEqual(len(tones), len(TIME_SLOTS))

    def test_quiet_hours_overnight(self) -> None:
        cfg = AppConfig(quiet_hours_enabled=True, quiet_start="23:00", quiet_end="07:00")
        self.assertTrue(is_in_quiet_hours(datetime(2026, 12, 31, 23, 30), cfg))
        self.assertTrue(is_in_quiet_hours(datetime(2026, 12, 31, 2, 0), cfg))
        self.assertFalse(is_in_quiet_hours(datetime(2026, 12, 31, 7, 0), cfg))
        self.assertFalse(is_in_quiet_hours(datetime(2026, 12, 31, 15, 0), cfg))

    def test_quiet_hours_disabled(self) -> None:
        cfg = AppConfig(quiet_hours_enabled=False, quiet_start="23:00", quiet_end="07:00")
        self.assertFalse(is_in_quiet_hours(datetime(2026, 12, 31, 1, 0), cfg))

    def test_build_context_supports_explicit_slot_and_recent_quotes(self) -> None:
        now = datetime(2026, 12, 31, 10, 35)
        ctx = build_context(now=now, recent_quotes=["A"])
        self.assertEqual(ctx.time_slot, "morning")
        self.assertEqual(ctx.voice.label, "Buổi sáng")
        self.assertEqual(ctx.recent_quotes, ("A",))

        override = build_context(now=now, recent_quotes=[], time_slot="evening")
        self.assertEqual(override.time_slot, "evening")
        self.assertEqual(override.voice.label, "Buổi tối")

    def test_select_topic_hint_covers_all_slots_and_avoids_recent_hints(self) -> None:
        import random

        for slot in TIME_SLOTS:
            hints = SLOT_TOPIC_HINTS[slot]
            self.assertGreaterEqual(len(hints), 15)
            recent = list(hints[:-1])
            picked = select_topic_hint(
                time_slot=slot,
                recent_hints=recent,
                rng=random.Random(7),
            )
            self.assertEqual(picked, hints[-1])


if __name__ == "__main__":
    unittest.main()
