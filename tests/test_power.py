"""Unit tests for Linux /sys/class/power_supply background refill guards."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.power import can_run_background_refill


class TestPowerGuard(unittest.TestCase):
    def _write_supply(self, root: Path, name: str, files: dict[str, str]) -> None:
        entry = root / name
        entry.mkdir(parents=True, exist_ok=True)
        for filename, content in files.items():
            (entry / filename).write_text(content + "\n", encoding="utf-8")

    def test_desktop_without_batteries_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            allowed, reason = can_run_background_refill(30, Path(tmp))
            self.assertTrue(allowed)
            self.assertEqual(reason, "desktop_no_battery")

    def test_missing_directory_is_allowed(self) -> None:
        allowed, reason = can_run_background_refill(30, Path("/tmp/does_not_exist_power_dir_xyz"))
        self.assertTrue(allowed)
        self.assertEqual(reason, "desktop_no_battery")

    def test_laptop_on_ac_power_is_allowed_even_with_low_battery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_supply(root, "AC", {"type": "Mains", "online": "1"})
            self._write_supply(
                root, "BAT0", {"type": "Battery", "status": "Charging", "capacity": "12"}
            )
            allowed, reason = can_run_background_refill(30, root)
            self.assertTrue(allowed)
            self.assertEqual(reason, "ac_power")

    def test_laptop_discharging_above_threshold_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_supply(root, "AC", {"type": "Mains", "online": "0"})
            self._write_supply(
                root, "BAT0", {"type": "Battery", "status": "Discharging", "capacity": "55"}
            )
            allowed, reason = can_run_background_refill(30, root)
            self.assertTrue(allowed)
            self.assertEqual(reason, "battery_55pct")

    def test_laptop_discharging_below_threshold_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_supply(root, "AC", {"type": "Mains", "online": "0"})
            self._write_supply(
                root, "BAT0", {"type": "Battery", "status": "Discharging", "capacity": "18"}
            )
            allowed, reason = can_run_background_refill(30, root)
            self.assertFalse(allowed)
            self.assertEqual(reason, "low_battery_18pct")

    def test_zero_threshold_disables_battery_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_supply(
                root, "BAT0", {"type": "Battery", "status": "Discharging", "capacity": "8"}
            )
            allowed, reason = can_run_background_refill(0, root)
            self.assertTrue(allowed)
            self.assertEqual(reason, "battery_guard_disabled")


if __name__ == "__main__":
    unittest.main()
