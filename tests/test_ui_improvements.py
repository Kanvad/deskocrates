"""Unit tests for palette-aware theme, history search/filter, snooze, tray, and settings UI."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTime
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from core.models import AppConfig, QuoteResult
from core.orchestrator import QuoteOrchestrator
from core.storage import Storage
from ui.icons import build_app_icon, render_icon
from ui.main_window import MainWindow, compute_next_slot_boundary
from ui.settings_dialog import SettingsDialog
from ui.stylesheet import build_stylesheet
from ui.theme import (
    SLOT_ACCENTS,
    blend_colors,
    clear_font_cache,
    derive_tokens,
    is_dark_palette,
    resolve_font_family,
    slot_accent,
)
from ui.tray import TrayController
from ui.widgets import SlotPoolBar


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    return QApplication([])


def _make_palette(dark: bool) -> QPalette:
    pal = QPalette()
    if dark:
        pal.setColor(QPalette.ColorRole.Window, QColor("#202326"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#eff0f1"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#1b1e20"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#3daee9"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#fcfcfc"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#eff0f1"))
    else:
        pal.setColor(QPalette.ColorRole.Window, QColor("#eff0f1"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#232629"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#fcfcfc"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#3daee9"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#232629"))
    return pal


class TestThemeSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _get_qapp()

    def test_dark_and_light_palette_detection_and_slot_accents(self) -> None:
        dark_pal = _make_palette(dark=True)
        light_pal = _make_palette(dark=False)

        self.assertTrue(is_dark_palette(dark_pal))
        self.assertFalse(is_dark_palette(light_pal))

        for slot, colors in SLOT_ACCENTS.items():
            self.assertEqual(slot_accent(slot, dark_pal).name().lower(), colors["dark"].lower())
            self.assertEqual(slot_accent(slot, light_pal).name().lower(), colors["light"].lower())

        dark_tokens = derive_tokens(dark_pal, "morning")
        light_tokens = derive_tokens(light_pal, "morning")
        self.assertNotEqual(dark_tokens.surface.name(), light_tokens.surface.name())

    def test_blend_colors_clamps_ratio(self) -> None:
        a = QColor(0, 0, 0)
        b = QColor(200, 100, 50)
        self.assertEqual(blend_colors(a, b, -1.0).getRgb()[:3], (0, 0, 0))
        self.assertEqual(blend_colors(a, b, 2.0).getRgb()[:3], (200, 100, 50))
        self.assertEqual(blend_colors(a, b, 0.5).getRgb()[:3], (100, 50, 25))

    def test_resolve_font_family_falls_back_gracefully(self) -> None:
        clear_font_cache()
        with patch("ui.theme.QFontDatabase.families", return_value=["DejaVu Serif", "Noto Sans"]):
            chosen = resolve_font_family(("NonExistentFont", "DejaVu Serif"), fallback="fallback")
            self.assertEqual(chosen, "DejaVu Serif")
            missing = resolve_font_family(("NoSuchA", "NoSuchB"), fallback="fallback")
            self.assertEqual(missing, "fallback")
        clear_font_cache()

    def test_stylesheet_and_icons_render(self) -> None:
        for dark in (True, False):
            pal = _make_palette(dark=dark)
            qss = build_stylesheet(pal, "evening")
            self.assertIn("#HeroQuoteCard", qss)
            self.assertIn("#CompactCombo::drop-down", qss)
            self.assertIn("#CountdownProgress", qss)
            self.assertNotIn("opacity:", qss)

        color = QColor("#eff0f1")
        for name in ("settings", "star", "star_filled", "copy", "check", "pause", "play", "clear", "search"):
            icon = render_icon(name, color, 16)
            self.assertFalse(icon.isNull(), f"icon {name} should not be null")

        self.assertFalse(build_app_icon(active=True, busy=False).isNull())
        self.assertFalse(build_app_icon(active=False, busy=False).isNull())
        self.assertFalse(build_app_icon(active=True, busy=True).isNull())


class TestStorageSearchAndFavorites(unittest.TestCase):
    def _seed_storage(self, tmp: str) -> Storage:
        storage = Storage(db_path=Path(tmp) / "history.db", config_path=Path(tmp) / "config.json")
        samples = [
            QuoteResult(
                text="Cà phê buổi sáng 100% tỉnh táo.",
                time_slot="morning",
                notification_title="Triết lý buổi sáng",
                source="offline",
                arc_title="Khởi đầu tỉnh táo",
                is_favorite=True,
                created_at="2027-01-01T08:15:00",
            ),
            QuoteResult(
                text="Cơm trưa xong trọng lực mặt bàn tăng gấp đôi.",
                time_slot="noon",
                notification_title="Triết lý buổi trưa",
                source="llama_cpp",
                arc_title="Trọng lực bàn làm việc",
                is_favorite=False,
                created_at="2027-01-01T12:20:00",
            ),
            QuoteResult(
                text="Lời hứa ngủ sớm lúc tối muộn luôn rất mơ mộng.",
                time_slot="evening",
                notification_title="Triết lý buổi tối",
                source="offline",
                arc_title="Lời hứa ngủ sớm",
                is_favorite=True,
                created_at="2027-01-01T22:10:00",
            ),
        ]
        for q in samples:
            storage.save_quote(q)
        return storage

    def test_search_filter_slot_and_wildcard_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = self._seed_storage(tmp)
            self.assertEqual(storage.get_favorites_count(), 2)

            found_morning = storage.get_recent_quotes(time_slot="morning")
            self.assertEqual(len(found_morning), 1)
            self.assertIn("Cà phê", found_morning[0].text)

            found_fav_search = storage.get_recent_quotes(
                favorites_only=True,
                search_query="ngủ sớm",
            )
            self.assertEqual(len(found_fav_search), 1)
            self.assertEqual(found_fav_search[0].time_slot, "evening")

            # Literal '%' matches only the row containing '100%'
            found_pct = storage.get_recent_quotes(search_query="%")
            self.assertEqual(len(found_pct), 1)
            self.assertIn("100%", found_pct[0].text)

            # Literal '_' does not act as single-char wildcard
            found_underscore = storage.get_recent_quotes(search_query="C_ phê")
            self.assertEqual(len(found_underscore), 0)

            # Searching arc_title works too
            found_arc = storage.get_recent_quotes(search_query="Trọng lực")
            self.assertEqual(len(found_arc), 1)
            self.assertEqual(found_arc[0].source, "llama_cpp")


class TestSnoozeAndMainWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _get_qapp()

    def test_compute_next_slot_boundary(self) -> None:
        self.assertEqual(
            compute_next_slot_boundary(datetime(2027, 1, 1, 2, 15)),
            datetime(2027, 1, 1, 5, 0),
        )
        self.assertEqual(
            compute_next_slot_boundary(datetime(2027, 1, 1, 8, 30)),
            datetime(2027, 1, 1, 11, 0),
        )
        self.assertEqual(
            compute_next_slot_boundary(datetime(2027, 1, 1, 12, 0)),
            datetime(2027, 1, 1, 14, 0),
        )
        self.assertEqual(
            compute_next_slot_boundary(datetime(2027, 1, 1, 16, 45)),
            datetime(2027, 1, 1, 18, 0),
        )
        self.assertEqual(
            compute_next_slot_boundary(datetime(2027, 1, 1, 21, 10)),
            datetime(2027, 1, 2, 5, 0),
        )

    def test_mainwindow_snooze_custom_interval_and_palette_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(db_path=Path(tmp) / "history.db", config_path=Path(tmp) / "config.json")
            storage.save_config(AppConfig(interval_minutes=20))
            orchestrator = QuoteOrchestrator(storage=storage)
            tray = TrayController()
            window = MainWindow(
                storage=storage,
                orchestrator=orchestrator,
                app_root=Path(tmp),
                tray=tray,
            )
            try:
                # Custom interval pill displayed when interval is not a preset
                window.show()
                window._refresh_header_and_controls()
                self.assertFalse(window.custom_interval_pill.isHidden())
                self.assertEqual(window.custom_interval_pill.text(), "20p")

                # Switching to preset hides custom pill
                window.set_interval_minutes(30)
                self.assertTrue(window.custom_interval_pill.isHidden())
                self.assertTrue(window._preset_buttons[30].isChecked())

                # Snooze state updates countdown & tray
                base = datetime.now()
                window.snooze_for_minutes(30, now=base)
                self.assertTrue(window.is_snoozed(now=base))
                self.assertFalse(window.is_snoozed(now=base + timedelta(minutes=31)))
                window.cancel_snooze()
                self.assertFalse(window.is_snoozed(now=base))

                # Snooze until next slot boundary
                window.snooze_until_next_slot(now=base)
                self.assertEqual(window._snooze_until, compute_next_slot_boundary(base))

                # Trigger quote & copy feedback (with notification mocked)
                with patch("ui.main_window.send_desktop_notification", return_value=(True, None)):
                    window.trigger_quote(manual=True)
                self.assertIsNotNone(window._current_quote)
                self.assertTrue(window.fav_btn.isEnabled())
                self.assertTrue(window.copy_btn.isEnabled())

                window._copy_current_quote()
                self.assertEqual(window.copy_btn.text(), "Đã chép")

                # Toggle favorite updates badge count
                window._toggle_current_favorite()
                self.assertEqual(window.filter_fav_btn.text(), "Đã lưu (1)")

                # Palette switch hot-updates stylesheet without error
                window._on_palette_changed(_make_palette(dark=False))
                self.assertIn("#HeroQuoteCard", window.styleSheet())
            finally:
                window._shutdown_workers()
                window.close()


class TestSettingsAndTray(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _get_qapp()

    def test_settings_dialog_tabs_and_quiet_time_edit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(quiet_hours_enabled=False, quiet_start="22:30", quiet_end="06:45")
            dialog = SettingsDialog(
                config=cfg,
                app_root=Path(tmp),
                pool_counts_fn=lambda _c: {"morning": 5, "noon": 1, "afternoon": 3, "evening": 0},
            )
            self.assertEqual(dialog.tabs.count(), 2)
            self.assertFalse(dialog.quiet_start_edit.isEnabled())
            self.assertFalse(dialog.quiet_end_edit.isEnabled())

            dialog.quiet_check.setChecked(True)
            self.assertTrue(dialog.quiet_start_edit.isEnabled())
            self.assertTrue(dialog.quiet_end_edit.isEnabled())

            dialog.quiet_start_edit.setTime(QTime(23, 15))
            dialog.quiet_end_edit.setTime(QTime(7, 30))

            with patch("ui.settings_dialog.set_autostart_enabled"):
                dialog._on_accept()
            result = dialog.result_config()
            self.assertTrue(result.quiet_hours_enabled)
            self.assertEqual(result.quiet_start, "23:15")
            self.assertEqual(result.quiet_end, "07:30")

    def test_slot_pool_bar_low_property(self) -> None:
        bar = SlotPoolBar("morning", "Sáng")
        bar.set_values(count=1, target=5, low_watermark=2)
        self.assertEqual(bar.bar.property("low"), "true")
        self.assertEqual(bar.count_label.text(), "1/5")

        bar.set_values(count=4, target=5, low_watermark=2)
        self.assertEqual(bar.bar.property("low"), "false")
        self.assertEqual(bar.count_label.text(), "4/5")

    def test_tray_update_state_snooze_and_refill(self) -> None:
        tray = TrayController()
        tray.update_state(
            enabled=True,
            interval_minutes=30,
            countdown_text="25p",
            snooze_until_text="14:30",
            refilling=True,
            has_last_quote=True,
        )
        self.assertTrue(tray._action_cancel_snooze.isEnabled())
        self.assertTrue(tray._action_copy_last.isEnabled())
        self.assertIn("14:30", tray.toolTip())

        tray.update_state(
            enabled=True,
            interval_minutes=30,
            countdown_text="10p",
            snooze_until_text="",
            refilling=True,
            has_last_quote=False,
        )
        self.assertFalse(tray._action_cancel_snooze.isEnabled())
        self.assertFalse(tray._action_copy_last.isEnabled())
        self.assertIn("Đang nạp AI", tray.toolTip())


if __name__ == "__main__":
    unittest.main()
