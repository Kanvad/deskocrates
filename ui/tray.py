"""KDE System Tray controller using an in-memory painted glyph and plain-text menu."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon, QWidget


def build_minimal_tray_icon(active: bool = True) -> QIcon:
    """Paint a crisp monochrome 'D' badge in memory (no external image/SVG files)."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    bg_color = QColor("#2d5a7b") if active else QColor("#666666")
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(bg_color)
    painter.drawRoundedRect(4, 4, size - 8, size - 8, 12, 12)

    painter.setPen(QColor("#ffffff"))
    font = QFont("Sans Serif", 34, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "D")
    painter.end()

    return QIcon(pixmap)


class TrayController(QSystemTrayIcon):
    """Plain-text KDE System Tray icon and context menu."""

    trigger_now_requested = pyqtSignal()
    toggle_enabled_requested = pyqtSignal()
    interval_selected = pyqtSignal(int)
    toggle_window_requested = pyqtSignal()
    quit_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        self._icon_active = build_minimal_tray_icon(active=True)
        self._icon_paused = build_minimal_tray_icon(active=False)
        super().__init__(self._icon_active, parent)
        self._last_enabled: bool | None = True
        self._last_toggle_text: str = ""
        self._last_tooltip: str = "Deskocrates"
        self._last_interval: int | None = None
        self.setToolTip(self._last_tooltip)

        self._menu = QMenu()

        self._action_now = QAction("Bắn một câu ngay", self._menu)
        self._action_now.triggered.connect(self.trigger_now_requested.emit)
        self._menu.addAction(self._action_now)

        self._action_toggle = QAction("Tạm dừng hẹn giờ", self._menu)
        self._action_toggle.triggered.connect(self.toggle_enabled_requested.emit)
        self._menu.addAction(self._action_toggle)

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

    def update_state(self, enabled: bool, interval_minutes: int, countdown_text: str) -> None:
        if enabled != self._last_enabled:
            self.setIcon(self._icon_active if enabled else self._icon_paused)
            self._last_enabled = enabled

        if enabled:
            toggle_text = f"Tạm dừng hẹn giờ ({countdown_text})"
            tooltip_text = f"Deskocrates - Đang chạy ({countdown_text})"
        else:
            toggle_text = "Tiếp tục hẹn giờ"
            tooltip_text = "Deskocrates - Đang tạm dừng"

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
