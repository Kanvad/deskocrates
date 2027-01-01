"""KDE System Tray controller using an in-memory painted glyph and plain-text menu."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from ui.icons import build_app_icon


def build_minimal_tray_icon(active: bool = True, busy: bool = False) -> QIcon:
    """Paint a crisp 'D' badge in memory (active, paused, or refilling)."""
    return build_app_icon(active=active, busy=busy)


class TrayController(QSystemTrayIcon):
    """Plain-text KDE System Tray icon and context menu."""

    trigger_now_requested = pyqtSignal()
    copy_last_requested = pyqtSignal()
    toggle_enabled_requested = pyqtSignal()
    interval_selected = pyqtSignal(int)
    snooze_minutes_requested = pyqtSignal(int)
    snooze_until_next_slot_requested = pyqtSignal()
    cancel_snooze_requested = pyqtSignal()
    open_settings_requested = pyqtSignal()
    toggle_window_requested = pyqtSignal()
    quit_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        self._icon_active = build_minimal_tray_icon(active=True, busy=False)
        self._icon_paused = build_minimal_tray_icon(active=False, busy=False)
        self._icon_busy = build_minimal_tray_icon(active=True, busy=True)
        super().__init__(self._icon_active, parent)

        self._last_icon_state: tuple[bool, bool] | None = (True, False)
        self._last_toggle_text: str = ""
        self._last_tooltip: str = "Deskocrates"
        self._last_interval: int | None = None
        self.setToolTip(self._last_tooltip)

        self._menu = QMenu()

        self._action_now = QAction("Bắn một câu ngay", self._menu)
        self._action_now.triggered.connect(self.trigger_now_requested.emit)
        self._menu.addAction(self._action_now)

        self._action_copy_last = QAction("Copy câu gần nhất", self._menu)
        self._action_copy_last.setEnabled(False)
        self._action_copy_last.triggered.connect(self.copy_last_requested.emit)
        self._menu.addAction(self._action_copy_last)

        self._action_toggle = QAction("Tạm dừng hẹn giờ", self._menu)
        self._action_toggle.triggered.connect(self.toggle_enabled_requested.emit)
        self._menu.addAction(self._action_toggle)

        self._snooze_menu = QMenu("Hoãn thông báo", self._menu)
        for label, minutes in (
            ("15 phút", 15),
            ("30 phút", 30),
            ("1 giờ", 60),
        ):
            act = QAction(label, self._snooze_menu)
            act.triggered.connect(
                lambda _checked=False, m=minutes: self.snooze_minutes_requested.emit(m)
            )
            self._snooze_menu.addAction(act)

        self._action_snooze_slot = QAction("Đến hết khung giờ này", self._snooze_menu)
        self._action_snooze_slot.triggered.connect(
            self.snooze_until_next_slot_requested.emit
        )
        self._snooze_menu.addAction(self._action_snooze_slot)

        self._snooze_menu.addSeparator()
        self._action_cancel_snooze = QAction("Hủy hoãn", self._snooze_menu)
        self._action_cancel_snooze.setEnabled(False)
        self._action_cancel_snooze.triggered.connect(self.cancel_snooze_requested.emit)
        self._snooze_menu.addAction(self._action_cancel_snooze)
        self._menu.addMenu(self._snooze_menu)

        self._interval_menu = QMenu("Chu kỳ thông báo", self._menu)
        self._interval_actions: dict[int, QAction] = {}
        for minutes in (15, 30, 45, 60):
            act = QAction(f"{minutes} phút", self._interval_menu)
            act.setCheckable(True)
            act.triggered.connect(lambda _checked=False, m=minutes: self.interval_selected.emit(m))
            self._interval_menu.addAction(act)
            self._interval_actions[minutes] = act
        self._menu.addMenu(self._interval_menu)

        self._menu.addSeparator()

        self._action_settings = QAction("Cài đặt...", self._menu)
        self._action_settings.triggered.connect(self.open_settings_requested.emit)
        self._menu.addAction(self._action_settings)

        self._action_open = QAction("Mở / Ẩn cửa sổ", self._menu)
        self._action_open.triggered.connect(self.toggle_window_requested.emit)
        self._menu.addAction(self._action_open)

        self._action_quit = QAction("Thoát hẳn", self._menu)
        self._action_quit.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(self._action_quit)

        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_window_requested.emit()

    def update_state(
        self,
        enabled: bool,
        interval_minutes: int,
        countdown_text: str,
        snooze_until_text: str = "",
        refilling: bool = False,
        has_last_quote: bool = False,
    ) -> None:
        icon_state = (enabled, refilling)
        if icon_state != self._last_icon_state:
            if not enabled:
                self.setIcon(self._icon_paused)
            elif refilling:
                self.setIcon(self._icon_busy)
            else:
                self.setIcon(self._icon_active)
            self._last_icon_state = icon_state

        is_snoozed = bool(enabled and snooze_until_text)
        self._action_cancel_snooze.setEnabled(is_snoozed)
        self._action_copy_last.setEnabled(has_last_quote)

        if not enabled:
            toggle_text = "Tiếp tục hẹn giờ"
            tooltip_text = "Deskocrates - Đang tạm dừng"
        elif is_snoozed:
            toggle_text = f"Tạm dừng hẹn giờ (hoãn đến {snooze_until_text})"
            tooltip_text = f"Deskocrates - Đang hoãn đến {snooze_until_text}"
        else:
            toggle_text = f"Tạm dừng hẹn giờ ({countdown_text})"
            suffix = " · Đang nạp AI" if refilling else ""
            tooltip_text = f"Deskocrates - Đang chạy ({countdown_text}){suffix}"

        if toggle_text != self._last_toggle_text:
            self._action_toggle.setText(toggle_text)
            self._last_toggle_text = toggle_text

        if tooltip_text != self._last_tooltip:
            self.setToolTip(tooltip_text)
            self._last_tooltip = tooltip_text

        if interval_minutes != self._last_interval:
            for minutes, action in self._interval_actions.items():
                action.setChecked(minutes == interval_minutes)
            self._last_interval = interval_minutes
