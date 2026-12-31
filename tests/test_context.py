"""Unit tests for context collection, voice mapping, and quiet hours."""

from __future__ import annotations

import unittest
from datetime import datetime

from core.context import (
    TIME_SLOTS,
    VOICE_PROFILES,
    build_context,
    is_in_quiet_hours,
    resolve_time_slot,
)
from core.models import AppConfig


class TestContext(unittest.TestCase):
    def test_resolve_time_slots_cover_full_day(self) -> None:
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 6, 0)), "morning")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 10, 59)), "morning")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 11, 0)), "noon")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 13, 45)), "noon")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 14, 0)), "afternoon")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 17, 59)), "afternoon")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 18, 0)), "evening")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 21, 59)), "evening")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 22, 0)), "late_night")
        self.assertEqual(resolve_time_slot(datetime(2026, 12, 31, 2, 15)), "late_night")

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

    def test_build_context_computes_session_minutes(self) -> None:
        start = datetime(2026, 12, 31, 9, 0)
        now = datetime(2026, 12, 31, 10, 35)
        ctx = build_context(now=now, session_start=start, today_count=3, recent_quotes=["A"])
        self.assertEqual(ctx.time_slot, "morning")
        self.assertEqual(ctx.session_minutes, 95)
        self.assertEqual(ctx.today_count, 3)
        self.assertEqual(ctx.day_of_week_vi, "Thứ Năm")
        self.assertFalse(ctx.is_weekend)


if __name__ == "__main__":
    unittest.main()
