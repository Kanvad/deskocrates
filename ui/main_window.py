"""Palette-aware PyQt6 main window with 0ms delivery and background Rolling Pool refill."""

from __future__ import annotations

import html
import threading
from datetime import datetime, timedelta
from pathlib import Path

from PyQt6.QtCore import QPoint, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QCloseEvent,
    QKeyEvent,
    QKeySequence,
    QPalette,
    QShortcut,
    QShowEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.context import VOICE_PROFILES, is_in_quiet_hours, resolve_time_slot
from core.models import AppConfig, QuoteResult
from core.orchestrator import QuoteOrchestrator
from core.power import can_run_background_refill
from core.storage import Storage
from ui.notifier import send_desktop_notification
from ui.settings_dialog import SettingsDialog
from ui.theme import (
    SLOT_SHORT_LABELS,
    build_app_icon,
    build_stylesheet,
    derive_tokens,
    render_icon,
    resolve_mono_font,
    resolve_quote_font,
)
from ui.tray import TrayController
from ui.widgets import (
    CleanComboBox,
    ElidedLabel,
    EmptyStateWidget,
    HeroQuoteCard,
    QuoteHistoryDelegate,
    QuoteLabel,
)

SOURCE_LABELS: dict[str, str] = {
    "offline": "Offline Mạch",
    "llama_cpp": "GGUF",
}

PRESET_INTERVALS: tuple[int, ...] = (15, 30, 45, 60)
REFILL_CHECK_INTERVAL_SECONDS = 30
REFILL_ERROR_BACKOFF_SECONDS = 300


def compute_next_slot_boundary(now: datetime) -> datetime:
    """Return the exact datetime when the current time slot ends."""
    hour = now.hour
    if hour < 5:
        return now.replace(hour=5, minute=0, second=0, microsecond=0)
    if hour < 11:
        return now.replace(hour=11, minute=0, second=0, microsecond=0)
    if hour < 14:
        return now.replace(hour=14, minute=0, second=0, microsecond=0)
    if hour < 18:
        return now.replace(hour=18, minute=0, second=0, microsecond=0)
    return (now + timedelta(days=1)).replace(hour=5, minute=0, second=0, microsecond=0)


class _PoolRefillWorker(QThread):
    """Background worker that tops up the SQLite Rolling Pool without blocking the UI."""

    finished_refill = pyqtSignal(int, str, int, bool)

    def __init__(
        self,
        orchestrator: QuoteOrchestrator,
        config: AppConfig,
        config_generation: int,
        slot: str | None = None,
        refill_all: bool = False,
        manual: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._orchestrator = orchestrator
        self._config = AppConfig.from_dict(config.to_dict())
        self.config_generation = config_generation
        self._slot = slot
        self._refill_all = refill_all
        self._manual = manual
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        total_added = 0
        error_msg = ""
        try:
            if self._refill_all:
                while not self._cancel_event.is_set():
                    now = datetime.now()
                    next_slot = self._orchestrator.select_slot_to_refill(
                        config=self._config,
                        now=now,
                        force_full=True,
                    )
                    if next_slot is None:
                        break
                    added, err = self._orchestrator.refill_pool_slot(
                        config=self._config,
                        time_slot=next_slot,
                        now=now,
                        cancel_event=self._cancel_event,
                    )
                    total_added += added
                    if err:
                        error_msg = err
                        break
            else:
                added, err = self._orchestrator.refill_pool_slot(
                    config=self._config,
                    time_slot=self._slot,
                    now=datetime.now(),
                    cancel_event=self._cancel_event,
                )
                total_added = added
                error_msg = err or ""
        except Exception as exc:  # noqa: BLE001
            error_msg = str(exc)

        if not self._cancel_event.is_set():
            self.finished_refill.emit(
                total_added,
                error_msg,
                self.config_generation,
                self._manual,
            )


class MainWindow(QMainWindow):
    """Minimal palette-aware desktop window synced with KDE System Tray."""

    def __init__(
        self,
        storage: Storage,
        orchestrator: QuoteOrchestrator,
        app_root: Path,
        tray: TrayController | None = None,
    ) -> None:
        super().__init__()
        self.storage = storage
        self.orchestrator = orchestrator
        self.app_root = app_root
        self.tray = tray
        self.config = self.storage.load_config()

        self._current_quote: QuoteResult | None = None
        self._favorites_only = False
        self._search_query = ""
        self._refill_worker: _PoolRefillWorker | None = None
        self._config_generation: int = 0
        self._quitting = False
        self._snooze_until: datetime | None = None
        self._last_themed_slot: str = ""
        self._applying_theme = False
        self._copy_feedback_active = False
        self._transient_status: str = ""
        self._cached_pool_total: int = 0

        now = datetime.now()
        self._next_fire_at: datetime = now + timedelta(minutes=self.config.interval_minutes)
        self._paused_remaining_seconds: int = self.config.interval_minutes * 60
        self._next_refill_check_at: datetime = now + timedelta(seconds=3)

        self.setWindowTitle("Deskocrates")
        self.setWindowIcon(build_app_icon(active=True))
        self.setMinimumSize(420, 540)
        self.resize(460, 620)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1500)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)

        self._status_reset_timer = QTimer(self)
        self._status_reset_timer.setSingleShot(True)
        self._status_reset_timer.setInterval(4500)
        self._status_reset_timer.timeout.connect(self._clear_transient_status)

        self._search_debounce_timer = QTimer(self)
        self._search_debounce_timer.setSingleShot(True)
        self._search_debounce_timer.setInterval(120)
        self._search_debounce_timer.timeout.connect(self._refresh_history_view)

        self._build_ui()
        self._setup_shortcuts()
        self._connect_tray()
        self._apply_theme(force=True)
        self._refresh_pool_summary_cache()
        self._load_initial_history()

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._on_second_tick)
        self._tick_timer.start()

        self._refresh_header_and_controls(force_ui=True)
        app_instance = QApplication.instance()
        if isinstance(app_instance, QApplication):
            app_instance.paletteChanged.connect(self._on_palette_changed)
            app_instance.aboutToQuit.connect(self._shutdown_workers)

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("MainRoot")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(9)

        # --- Header (single compact row) ---
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        self.slot_badge = QLabel("Buổi tối")
        self.slot_badge.setObjectName("SlotBadge")
        top_row.addWidget(self.slot_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        self.context_label = ElidedLabel("")
        self.context_label.setObjectName("ContextSummary")
        top_row.addWidget(self.context_label, 1, Qt.AlignmentFlag.AlignVCenter)

        self.settings_btn = QPushButton()
        self.settings_btn.setObjectName("IconBtn")
        self.settings_btn.setIconSize(QSize(16, 16))
        self.settings_btn.setToolTip("Cài đặt (Ctrl+,)")
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self._open_settings)
        top_row.addWidget(self.settings_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(top_row)

        layout.addWidget(self._make_divider())

        # --- Hero Quote Card ---
        self.quote_card = HeroQuoteCard()
        card_layout = QVBoxLayout(self.quote_card)
        card_layout.setContentsMargins(20, 14, 14, 12)
        card_layout.setSpacing(10)

        self.quote_label = QuoteLabel()
        self.quote_label.setFont(resolve_quote_font(13.0))
        self._set_quote_label_text("Bấm nút bên dưới hoặc chờ hết chu kỳ để nhận câu đầu tiên.")
        card_layout.addWidget(self.quote_label)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self.quote_meta_label = QLabel("")
        self.quote_meta_label.setObjectName("QuoteMeta")
        meta_row.addWidget(self.quote_meta_label, 1, Qt.AlignmentFlag.AlignVCenter)

        self.fav_btn = QPushButton()
        self.fav_btn.setObjectName("CardActionBtn")
        self.fav_btn.setIconSize(QSize(15, 15))
        self.fav_btn.setEnabled(False)
        self.fav_btn.setToolTip("Lưu / Bỏ lưu câu này (Ctrl+S)")
        self.fav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fav_btn.clicked.connect(self._toggle_current_favorite)
        meta_row.addWidget(self.fav_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.copy_btn = QPushButton()
        self.copy_btn.setObjectName("CardActionBtn")
        self.copy_btn.setIconSize(QSize(15, 15))
        self.copy_btn.setEnabled(False)
        self.copy_btn.setToolTip("Sao chép câu vào clipboard (Ctrl+C)")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy_current_quote)
        meta_row.addWidget(self.copy_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        card_layout.addLayout(meta_row)

        layout.addWidget(self.quote_card)

        # --- Countdown Progress Bar + Clock + Pause ---
        timer_row = QHBoxLayout()
        timer_row.setSpacing(10)

        self.countdown_progress = QProgressBar()
        self.countdown_progress.setObjectName("CountdownProgress")
        self.countdown_progress.setTextVisible(False)
        self.countdown_progress.setRange(0, self.config.interval_minutes * 60)
        self.countdown_progress.setValue(self.config.interval_minutes * 60)
        timer_row.addWidget(self.countdown_progress, 1, Qt.AlignmentFlag.AlignVCenter)

        self.countdown_label = QLabel("30:00")
        self.countdown_label.setObjectName("CountdownLabel")
        self.countdown_label.setFont(resolve_mono_font(10.0))
        self.countdown_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        timer_row.addWidget(self.countdown_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.pause_btn = QPushButton()
        self.pause_btn.setObjectName("IconBtn")
        self.pause_btn.setIconSize(QSize(14, 14))
        self.pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_btn.clicked.connect(self.toggle_enabled)
        timer_row.addWidget(self.pause_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        layout.addLayout(timer_row)

        # --- Primary CTA ---
        self.trigger_btn = QPushButton("Bắn một câu ngay  (Space)")
        self.trigger_btn.setObjectName("PrimaryCTA")
        self.trigger_btn.setMinimumHeight(40)
        self.trigger_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.trigger_btn.clicked.connect(lambda: self.trigger_quote(manual=True))
        layout.addWidget(self.trigger_btn)

        # --- Compact Segmented Interval + Source Row ---
        control_row = QHBoxLayout()
        control_row.setSpacing(8)

        interval_caption = QLabel("Chu kỳ:")
        interval_caption.setObjectName("SectionLabel")
        control_row.addWidget(interval_caption)

        seg_frame = QFrame()
        seg_frame.setObjectName("SegmentGroup")
        seg_layout = QHBoxLayout(seg_frame)
        seg_layout.setContentsMargins(2, 2, 2, 2)
        seg_layout.setSpacing(2)

        self._preset_buttons: dict[int, QPushButton] = {}
        for minutes in PRESET_INTERVALS:
            btn = QPushButton(f"{minutes}p")
            btn.setObjectName("SegmentBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, m=minutes: self.set_interval_minutes(m))
            seg_layout.addWidget(btn)
            self._preset_buttons[minutes] = btn

        self.custom_interval_pill = QPushButton("")
        self.custom_interval_pill.setObjectName("SegmentBtn")
        self.custom_interval_pill.setCheckable(True)
        self.custom_interval_pill.setChecked(True)
        self.custom_interval_pill.setVisible(False)
        self.custom_interval_pill.setToolTip("Chu kỳ tùy chỉnh (chỉnh trong Cài đặt)")
        self.custom_interval_pill.clicked.connect(self._open_settings)
        seg_layout.addWidget(self.custom_interval_pill)

        control_row.addWidget(seg_frame)
        control_row.addStretch(1)

        src_caption = QLabel("Nguồn:")
        src_caption.setObjectName("SectionLabel")
        control_row.addWidget(src_caption)

        self.source_combo = CleanComboBox()
        self.source_combo.setObjectName("CompactCombo")
        for key, label in SOURCE_LABELS.items():
            self.source_combo.addItem(label, key)
        idx = self.source_combo.findData(self.config.source_mode)
        if idx >= 0:
            self.source_combo.setCurrentIndex(idx)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        control_row.addWidget(self.source_combo)

        layout.addLayout(control_row)
        layout.addWidget(self._make_divider())

        # --- History Header + Search + Filters ---
        hist_header = QHBoxLayout()
        hist_header.setSpacing(6)

        hist_title = QLabel("Lịch sử")
        hist_title.setObjectName("SectionLabel")
        hist_header.addWidget(hist_title)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("SearchInput")
        self.search_input.setPlaceholderText("Tìm nhanh...")
        self.search_input.textChanged.connect(self._on_search_changed)
        self._search_leading_action = QAction(self.search_input)
        self.search_input.addAction(
            self._search_leading_action,
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self._search_clear_action = QAction(self.search_input)
        self._search_clear_action.setToolTip("Xóa tìm kiếm")
        self._search_clear_action.setVisible(False)
        self._search_clear_action.triggered.connect(self._clear_search)
        self.search_input.addAction(
            self._search_clear_action,
            QLineEdit.ActionPosition.TrailingPosition,
        )
        hist_header.addWidget(self.search_input, 1)

        self.filter_all_btn = QPushButton("Tất cả")
        self.filter_all_btn.setObjectName("FilterPill")
        self.filter_all_btn.setCheckable(True)
        self.filter_all_btn.setChecked(True)
        self.filter_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.filter_all_btn.clicked.connect(lambda: self._set_history_filter(False))
        hist_header.addWidget(self.filter_all_btn)

        self.filter_fav_btn = QPushButton("Đã lưu (0)")
        self.filter_fav_btn.setObjectName("FilterPill")
        self.filter_fav_btn.setCheckable(True)
        self.filter_fav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.filter_fav_btn.clicked.connect(lambda: self._set_history_filter(True))
        hist_header.addWidget(self.filter_fav_btn)
        layout.addLayout(hist_header)

        # --- History List / Empty State ---
        self.history_stack = QStackedWidget()

        self.history_list = QListWidget()
        self.history_list.setObjectName("HistoryList")
        self.history_list.setItemDelegate(QuoteHistoryDelegate(self.history_list))
        self.history_list.setMouseTracking(True)
        self.history_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.history_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.history_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history_list.itemClicked.connect(self._on_history_item_clicked)
        self.history_list.itemDoubleClicked.connect(self._on_history_item_double_clicked)
        self.history_list.customContextMenuRequested.connect(self._show_history_context_menu)
        self.history_stack.addWidget(self.history_list)

        self.empty_state = EmptyStateWidget()
        self.history_stack.addWidget(self.empty_state)
        layout.addWidget(self.history_stack, 1)

        # --- Footer Status ---
        footer_row = QHBoxLayout()
        footer_row.setSpacing(6)
        self.footer_dot = QLabel()
        self.footer_dot.setFixedSize(7, 7)
        footer_row.addWidget(self.footer_dot, 0, Qt.AlignmentFlag.AlignVCenter)

        self.status_label = QLabel("")
        self.status_label.setObjectName("FooterStatus")
        self.status_label.setWordWrap(False)
        footer_row.addWidget(self.status_label, 1, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(footer_row)

    @staticmethod
    def _make_divider() -> QFrame:
        line = QFrame()
        line.setObjectName("SectionDivider")
        line.setFrameShape(QFrame.Shape.HLine)
        return line

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=lambda: self.trigger_quote(manual=True))
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=lambda: self.trigger_quote(manual=True))
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._toggle_current_favorite)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self._open_settings)
        QShortcut(QKeySequence("Ctrl+C"), self, activated=self._shortcut_copy)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._handle_escape)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space and not event.modifiers():
            focused = QApplication.focusWidget()
            if not isinstance(focused, QLineEdit):
                self.trigger_quote(manual=True)
                event.accept()
                return
        super().keyPressEvent(event)

    def _focus_search(self) -> None:
        self.search_input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_input.selectAll()

    def _shortcut_copy(self) -> None:
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit) and focused.hasSelectedText():
            focused.copy()
            return
        if self.quote_label.hasSelectedText():
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(self.quote_label.selectedText())
            return
        self._copy_current_quote()

    def _handle_escape(self) -> None:
        if self.search_input.hasFocus() and self.search_input.text():
            self._clear_search()
            self.search_input.clearFocus()
            return
        if self.tray is not None and self.tray.isVisible():
            self.hide()

    def _set_quote_label_text(self, text: str) -> None:
        escaped = html.escape(text, quote=False).replace("\n", "<br>")
        self.quote_label.setText(f'<p style="line-height: 145%; margin: 0;">{escaped}</p>')
        self._sync_quote_card_height()

    def _sync_quote_card_height(self) -> None:
        if self._quitting or not hasattr(self, "quote_card"):
            return
        # Derive inner label width cleanly from window width minus outer/card margins
        # (MainRoot: 16+16=32, HeroQuoteCard: 20+14 + borders 1+1 = 36)
        avail_w = max(200, self.width() - 32 - 36)
        quote_h = self.quote_label.sync_height_for_width(avail_w)
        # Card vertical budget: top(14) + quote_h + spacing(10) + meta_row(28) + bottom(12) + borders(4)
        card_h = quote_h + 68
        if self.quote_card.minimumHeight() != card_h or self.quote_card.maximumHeight() != card_h:
            self.quote_card.setFixedHeight(card_h)
            self.quote_card.updateGeometry()
        card_layout = self.quote_card.layout()
        if card_layout is not None:
            card_layout.invalidate()
            card_layout.activate()
        central = self.centralWidget()
        if central is not None and central.layout() is not None:
            central.layout().invalidate()
            central.layout().activate()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        QTimer.singleShot(0, self._sync_quote_card_height)

    def _active_theme_slot(self, now: datetime | None = None) -> str:
        if self._current_quote is not None and self._current_quote.time_slot in VOICE_PROFILES:
            return self._current_quote.time_slot
        return resolve_time_slot(now or datetime.now())

    def _on_palette_changed(self, palette: QPalette | None = None) -> None:
        if self._quitting or self._applying_theme:
            return
        self._apply_theme(force=True, palette=palette)

    def _base_palette(self, palette: QPalette | None = None) -> QPalette:
        if palette is not None:
            return palette
        app_instance = QApplication.instance()
        if isinstance(app_instance, QApplication):
            return app_instance.palette()
        return self.palette()

    def _apply_theme(
        self,
        force: bool = False,
        palette: QPalette | None = None,
    ) -> None:
        if self._applying_theme:
            return
        slot = self._active_theme_slot()
        if not force and slot == self._last_themed_slot:
            return
        self._applying_theme = True
        try:
            self._last_themed_slot = slot
            resolved_palette = self._base_palette(palette)
            self.quote_card.set_time_slot(slot)
            self.setStyleSheet(build_stylesheet(resolved_palette, slot))
            self._refresh_icons(resolved_palette)
            self._update_footer_dot(resolved_palette)
            viewport = self.history_list.viewport()
            if viewport is not None:
                viewport.update()
        finally:
            self._applying_theme = False

    def _refresh_icons(self, palette: QPalette | None = None) -> None:
        pal = self._base_palette(palette)
        icon_color = pal.color(QPalette.ColorRole.ButtonText)
        tokens = derive_tokens(pal, self._active_theme_slot())

        self.settings_btn.setIcon(render_icon("settings", icon_color, 16))
        self._search_leading_action.setIcon(render_icon("search", tokens.muted_text, 14))
        self._search_clear_action.setIcon(render_icon("clear", tokens.muted_text, 14))

        is_fav = bool(self._current_quote and self._current_quote.is_favorite)
        fav_color = tokens.accent if is_fav else tokens.muted_text
        self.fav_btn.setIcon(render_icon("star_filled" if is_fav else "star", fav_color, 15))
        self.fav_btn.setProperty("active", "true" if is_fav else "false")
        fav_style = self.fav_btn.style()
        if fav_style is not None:
            fav_style.unpolish(self.fav_btn)
            fav_style.polish(self.fav_btn)

        if self._copy_feedback_active:
            self.copy_btn.setIcon(render_icon("check", tokens.ok, 15))
            self.copy_btn.setText("Đã chép")
        else:
            self.copy_btn.setIcon(render_icon("copy", tokens.muted_text, 15))
            self.copy_btn.setText("")

        pause_icon_name = "pause" if self.config.enabled else "play"
        self.pause_btn.setIcon(render_icon(pause_icon_name, icon_color, 14))

    def _update_footer_dot(self, palette: QPalette | None = None) -> None:
        pal = self._base_palette(palette)
        tokens = derive_tokens(pal, self._active_theme_slot())
        if not self.config.enabled:
            color = tokens.muted_text
        elif self.is_snoozed():
            color = tokens.warn
        elif self._is_refilling():
            color = tokens.warn
        else:
            color = tokens.ok
        self.footer_dot.setStyleSheet(
            f"background-color: {color.name()}; border-radius: 3px;"
        )

    def _is_refilling(self) -> bool:
        return self._refill_worker is not None and self._refill_worker.isRunning()

    def _connect_tray(self) -> None:
        if self.tray is None:
            return
        self.tray.trigger_now_requested.connect(lambda: self.trigger_quote(manual=True))
        self.tray.copy_last_requested.connect(self._copy_current_quote)
        self.tray.toggle_enabled_requested.connect(self.toggle_enabled)
        self.tray.interval_selected.connect(self.set_interval_minutes)
        self.tray.snooze_minutes_requested.connect(self.snooze_for_minutes)
        self.tray.snooze_until_next_slot_requested.connect(self.snooze_until_next_slot)
        self.tray.cancel_snooze_requested.connect(self.cancel_snooze)
        self.tray.open_settings_requested.connect(self._open_settings)
        self.tray.toggle_window_requested.connect(self.toggle_visibility)
        self.tray.quit_requested.connect(self.quit_application)

    def _load_initial_history(self) -> None:
        recent = self.storage.get_recent_quotes(limit=40, favorites_only=self._favorites_only)
        self._render_history_list(recent)
        self._update_favorites_badge()
        if recent and self._current_quote is None:
            self._display_quote(recent[0])

    def _update_favorites_badge(self) -> None:
        count = self.storage.get_favorites_count()
        self.filter_fav_btn.setText(f"Đã lưu ({count})")

    def _refresh_history_view(self) -> None:
        quotes = self.storage.get_recent_quotes(
            limit=40,
            favorites_only=self._favorites_only,
            search_query=self._search_query,
        )
        self._render_history_list(quotes)
        self._update_favorites_badge()

    def _render_history_list(self, quotes: list[QuoteResult]) -> None:
        self.history_list.clear()
        if not quotes:
            if self._search_query.strip():
                self.empty_state.set_message(
                    "Không tìm thấy kết quả",
                    f'Không có câu nào khớp với "{self._search_query.strip()}".',
                )
            elif self._favorites_only:
                self.empty_state.set_message(
                    "Chưa có câu nào được lưu",
                    "Bấm biểu tượng ngôi sao trên thẻ câu hoặc nhấn Ctrl+S để lưu lại.",
                )
            else:
                self.empty_state.set_message(
                    "Chưa có lịch sử",
                    "Bấm \"Bắn một câu ngay\" hoặc nhấn Space để nhận câu đầu tiên.",
                )
            self.history_stack.setCurrentWidget(self.empty_state)
            return

        for q in quotes:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, q)
            self.history_list.addItem(item)
        self.history_stack.setCurrentWidget(self.history_list)

    def _display_quote(self, quote: QuoteResult) -> None:
        self._current_quote = quote
        self._set_quote_label_text(quote.text)

        time_part = quote.created_at[11:16] if len(quote.created_at) >= 16 else ""
        slot_name = SLOT_SHORT_LABELS.get(quote.time_slot, quote.time_slot)
        meta_parts = [p for p in (time_part, slot_name) if p]
        if quote.beat_index and quote.beat_total:
            meta_parts.append(f"Nhịp {quote.beat_index}/{quote.beat_total}")
        if quote.arc_title:
            meta_parts.append(quote.arc_title)
        if quote.source == "llama_cpp":
            meta_parts.append("AI nội bộ")
        self.quote_meta_label.setText(" · ".join(meta_parts))

        self.fav_btn.setEnabled(quote.record_id is not None)
        self.copy_btn.setEnabled(True)
        self._apply_theme(force=False)
        self._refresh_icons()

    def _on_search_changed(self, text: str) -> None:
        self._search_query = text
        self._search_clear_action.setVisible(bool(text))
        self._search_debounce_timer.start()

    def _clear_search(self) -> None:
        self.search_input.clear()
        self._search_query = ""
        self._search_clear_action.setVisible(False)
        self._search_debounce_timer.stop()
        self._refresh_history_view()

    def _set_history_filter(self, favorites_only: bool) -> None:
        self._favorites_only = favorites_only
        self.filter_all_btn.setChecked(not favorites_only)
        self.filter_fav_btn.setChecked(favorites_only)
        self._refresh_history_view()

    def _on_history_item_clicked(self, item: QListWidgetItem) -> None:
        quote = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(quote, QuoteResult):
            self._display_quote(quote)

    def _on_history_item_double_clicked(self, item: QListWidgetItem) -> None:
        quote = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(quote, QuoteResult):
            self._display_quote(quote)
            self._copy_text_to_clipboard(quote.text, update_button=True)

    def _show_history_context_menu(self, pos: QPoint) -> None:
        item = self.history_list.itemAt(pos)
        if item is None:
            return
        quote = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(quote, QuoteResult):
            return

        menu = QMenu(self)
        copy_act = menu.addAction("Sao chép câu")
        fav_label = "Bỏ lưu" if quote.is_favorite else "Lưu câu này"
        fav_act = menu.addAction(fav_label)
        fav_act.setEnabled(quote.record_id is not None)
        resend_act = menu.addAction("Gửi lại thành thông báo")

        viewport = self.history_list.viewport()
        chosen = (
            menu.exec(viewport.mapToGlobal(pos)) if viewport is not None else None
        )
        if chosen is copy_act:
            self._copy_text_to_clipboard(quote.text, update_button=False)
        elif chosen is fav_act and quote.record_id is not None:
            self._toggle_favorite_for_quote(quote)
        elif chosen is resend_act:
            self._resend_notification(quote)

    def _resend_notification(self, quote: QuoteResult) -> None:
        ok, err = send_desktop_notification(quote, self.config)
        if not ok and self.tray is not None:
            self.tray.showMessage(
                quote.notification_title,
                quote.text,
                self.tray.MessageIcon.NoIcon,
                self.config.notify_timeout_ms,
            )
        self._set_transient_status(
            "Đã gửi lại thông báo." if ok else f"Gửi lại thất bại: {err}"
        )

    def _set_transient_status(self, message: str) -> None:
        self._transient_status = message
        self.status_label.setText(message)
        self._status_reset_timer.start()

    def _clear_transient_status(self) -> None:
        self._transient_status = ""
        self._update_footer_text()

    def _refresh_pool_summary_cache(self) -> None:
        if self.config.source_mode != "llama_cpp":
            self._cached_pool_total = 0
            return
        counts = self.orchestrator.get_pool_status(self.config)
        self._cached_pool_total = sum(counts.values())

    def _update_footer_text(self) -> None:
        if self._transient_status:
            self.status_label.setText(self._transient_status)
            return

        if not self.config.enabled:
            self.status_label.setText("Hẹn giờ đang tạm dừng")
        elif self.is_snoozed() and self._snooze_until is not None:
            self.status_label.setText(
                f"Đang hoãn thông báo đến {self._snooze_until.strftime('%H:%M')}"
            )
        elif self.config.source_mode == "llama_cpp":
            target_total = self.config.pool_target_per_slot * 4
            suffix = " · Đang nạp nền..." if self._is_refilling() else ""
            self.status_label.setText(
                f"AI Nội bộ · Kho: {self._cached_pool_total}/{target_total} câu{suffix}"
            )
        else:
            self.status_label.setText("Offline Mạch · Phản hồi 0ms")
        self._update_footer_dot()

    # --- Snooze & Countdown ---

    def is_snoozed(self, now: datetime | None = None) -> bool:
        if self._snooze_until is None:
            return False
        ref = now or datetime.now()
        return ref < self._snooze_until

    def snooze_for_minutes(self, minutes: int, now: datetime | None = None) -> None:
        ref = now or datetime.now()
        clamped = max(1, min(720, int(minutes)))
        self._snooze_until = ref + timedelta(minutes=clamped)
        self._next_fire_at = self._snooze_until
        if not self.config.enabled:
            self.config.enabled = True
            self.storage.save_config(self.config)
        self._set_transient_status(
            f"Đã hoãn thông báo đến {self._snooze_until.strftime('%H:%M')}."
        )
        self._refresh_header_and_controls()

    def snooze_until_next_slot(self, now: datetime | None = None) -> None:
        ref = now or datetime.now()
        boundary = compute_next_slot_boundary(ref)
        self._snooze_until = boundary
        self._next_fire_at = boundary
        if not self.config.enabled:
            self.config.enabled = True
            self.storage.save_config(self.config)
        self._set_transient_status(
            f"Đã hoãn đến hết khung giờ ({boundary.strftime('%H:%M')})."
        )
        self._refresh_header_and_controls()

    def cancel_snooze(self) -> None:
        if self._snooze_until is None:
            return
        self._snooze_until = None
        self._reset_deadline()
        self._set_transient_status("Đã hủy hoãn thông báo.")
        self._refresh_header_and_controls()

    def _remaining_seconds(self, now: datetime | None = None) -> int:
        if not self.config.enabled:
            return max(0, self._paused_remaining_seconds)
        ref = now or datetime.now()
        delta = (self._next_fire_at - ref).total_seconds()
        return max(0, int(delta + 0.999)) if delta > 0 else 0

    def _reset_deadline(self, now: datetime | None = None) -> None:
        ref = now or datetime.now()
        self._next_fire_at = ref + timedelta(minutes=self.config.interval_minutes)
        self._paused_remaining_seconds = self.config.interval_minutes * 60

    def _format_countdown(self, seconds: int | None = None) -> str:
        secs = self._remaining_seconds() if seconds is None else max(0, seconds)
        mins, rem = divmod(secs, 60)
        return f"{mins:02d}:{rem:02d}"

    def _format_tray_countdown(self, seconds: int) -> str:
        if self.isVisible() and not self.isMinimized():
            return self._format_countdown(seconds)
        secs = max(0, seconds)
        if secs < 60:
            return "< 1p"
        return f"{(secs + 59) // 60}p"

    def showEvent(self, event: QShowEvent | None) -> None:  # noqa: N802
        super().showEvent(event)
        self._refresh_header_and_controls(force_ui=True)
        self._sync_quote_card_height()

    def _refresh_header_and_controls(self, force_ui: bool = False) -> None:
        now = datetime.now()
        if self._snooze_until is not None and now >= self._snooze_until:
            self._snooze_until = None

        remaining = self._remaining_seconds(now)
        countdown_str = self._format_countdown(remaining)
        snooze_text = (
            self._snooze_until.strftime("%H:%M") if self.is_snoozed(now) and self._snooze_until else ""
        )

        if force_ui or (self.isVisible() and not self.isMinimized()):
            slot = resolve_time_slot(now)
            voice = VOICE_PROFILES[slot]
            self.slot_badge.setText(voice.label)
            self.context_label.setText(voice.tone_summary)

            total_secs = max(1, self.config.interval_minutes * 60)
            self.countdown_progress.setRange(0, total_secs)
            self.countdown_progress.setValue(min(total_secs, remaining))

            if not self.config.enabled:
                self.countdown_label.setText("Tạm dừng")
                self.countdown_label.setObjectName("CountdownMuted")
                self.pause_btn.setToolTip("Tiếp tục hẹn giờ")
            elif snooze_text:
                self.countdown_label.setText(f"Hoãn {snooze_text}")
                self.countdown_label.setObjectName("CountdownMuted")
                self.pause_btn.setToolTip("Tạm dừng hẹn giờ")
            elif is_in_quiet_hours(now, self.config):
                self.countdown_label.setText("Yên lặng")
                self.countdown_label.setObjectName("CountdownMuted")
                self.pause_btn.setToolTip("Tạm dừng hẹn giờ")
            else:
                self.countdown_label.setText(countdown_str)
                self.countdown_label.setObjectName("CountdownLabel")
                self.pause_btn.setToolTip("Tạm dừng hẹn giờ")

            cd_style = self.countdown_label.style()
            if cd_style is not None:
                cd_style.unpolish(self.countdown_label)
                cd_style.polish(self.countdown_label)

            # Update segmented interval pills
            is_preset = self.config.interval_minutes in PRESET_INTERVALS
            for minutes, btn in self._preset_buttons.items():
                btn.setChecked(minutes == self.config.interval_minutes)
            self.custom_interval_pill.setVisible(not is_preset)
            if not is_preset:
                self.custom_interval_pill.setText(f"{self.config.interval_minutes}p")
                self.custom_interval_pill.setChecked(True)

            self._refresh_icons()
            self._update_footer_text()

        if self.tray is not None:
            self.tray.update_state(
                enabled=self.config.enabled,
                interval_minutes=self.config.interval_minutes,
                countdown_text=self._format_tray_countdown(remaining),
                snooze_until_text=snooze_text,
                refilling=self._is_refilling(),
                has_last_quote=self._current_quote is not None,
            )

    def _on_second_tick(self) -> None:
        now = datetime.now()
        if self.config.enabled:
            if self._snooze_until is not None and now >= self._snooze_until:
                self._snooze_until = None
                self._reset_deadline(now)
            elif not self.is_snoozed(now):
                remaining = self._remaining_seconds(now)
                if remaining <= 0:
                    self._reset_deadline(now)
                    if not is_in_quiet_hours(now, self.config):
                        self.trigger_quote(manual=False)

            if (
                self.config.source_mode == "llama_cpp"
                and now >= self._next_refill_check_at
                and not is_in_quiet_hours(now, self.config)
            ):
                self._next_refill_check_at = now + timedelta(
                    seconds=REFILL_CHECK_INTERVAL_SECONDS
                )
                self._maybe_start_pool_refill(now=now)

        self._refresh_header_and_controls()

    def _cancel_refill_worker(self) -> None:
        if self._refill_worker is not None and self._refill_worker.isRunning():
            self._refill_worker.cancel()

    def _maybe_start_pool_refill(self, now: datetime | None = None) -> bool:
        if self._quitting or not self.config.enabled or self.config.source_mode != "llama_cpp":
            return False
        if self._is_refilling():
            return False

        ref = now or datetime.now()
        if is_in_quiet_hours(ref, self.config):
            return False

        power_ok, _power_reason = can_run_background_refill(self.config.pool_min_battery_pct)
        if not power_ok:
            return False

        slot = self.orchestrator.select_slot_to_refill(config=self.config, now=ref)
        if slot is None:
            return False

        self._refill_worker = _PoolRefillWorker(
            orchestrator=self.orchestrator,
            config=self.config,
            config_generation=self._config_generation,
            slot=slot,
            refill_all=False,
            manual=False,
            parent=self,
        )
        self._refill_worker.finished_refill.connect(self._on_pool_refill_finished)
        self._refill_worker.start()
        self._update_footer_text()
        return True

    def start_manual_pool_refill(self, override_config: AppConfig | None = None) -> bool:
        """Start a manual full-pool refill across all 4 slots (bypasses battery guard)."""
        if self._quitting:
            return False
        if self._is_refilling():
            self._set_transient_status("Kho câu AI đang được nạp ở nền...")
            return False

        cfg = AppConfig.from_dict((override_config or self.config).to_dict())
        cfg.source_mode = "llama_cpp"

        slot = self.orchestrator.select_slot_to_refill(
            config=cfg,
            now=datetime.now(),
            force_full=True,
        )
        if slot is None:
            if self.orchestrator.get_active_model_fingerprint(cfg) is None:
                self._set_transient_status("Chưa tìm thấy tệp model .gguf để nạp kho câu AI.")
            else:
                self._set_transient_status("Kho câu AI cả 4 khung giờ đã đầy.")
            return False

        self._refill_worker = _PoolRefillWorker(
            orchestrator=self.orchestrator,
            config=cfg,
            config_generation=self._config_generation,
            slot=None,
            refill_all=True,
            manual=True,
            parent=self,
        )
        self._refill_worker.finished_refill.connect(self._on_pool_refill_finished)
        self._refill_worker.start()
        self._set_transient_status("Đang nạp kho câu AI dự trữ ở nền...")
        self._refresh_header_and_controls()
        return True

    def clear_quote_pool(self) -> int:
        self._cancel_refill_worker()
        removed = self.storage.clear_pool()
        self._refresh_pool_summary_cache()
        self._set_transient_status(f"Đã xóa {removed} câu chờ trong kho dự trữ AI.")
        return removed

    def _on_pool_refill_finished(
        self,
        added: int,
        error_msg: str,
        config_generation: int,
        manual: bool,
    ) -> None:
        if config_generation != self._config_generation:
            return

        now = datetime.now()
        self._refresh_pool_summary_cache()
        if error_msg and error_msg != "cancelled":
            self._next_refill_check_at = now + timedelta(seconds=REFILL_ERROR_BACKOFF_SECONDS)
            if manual:
                if added > 0:
                    self._set_transient_status(
                        f"Đã nạp {added} câu AI mới trước khi dừng ({error_msg})."
                    )
                else:
                    self._set_transient_status(f"Không thể nạp kho câu AI: {error_msg}")
            self._refresh_header_and_controls()
            return

        if manual:
            self._set_transient_status(
                f"Đã nạp xong {added} câu AI mới (kho: {self._cached_pool_total} câu)."
            )
        elif added > 0:
            self._set_transient_status(
                f"Đã nạp nền thêm {added} câu AI (kho: {self._cached_pool_total} câu)."
            )
        self._refresh_header_and_controls()

    def set_interval_minutes(self, minutes: int) -> None:
        clamped = max(1, min(360, int(minutes)))
        self.config.interval_minutes = clamped
        self._snooze_until = None
        self.storage.save_config(self.config)
        self._reset_deadline()
        self._set_transient_status(f"Đã đặt chu kỳ: mỗi {clamped} phút.")
        self._refresh_header_and_controls()

    def toggle_enabled(self) -> None:
        now = datetime.now()
        if self.config.enabled:
            self._paused_remaining_seconds = self._remaining_seconds(now)
            self._snooze_until = None
            self.config.enabled = False
            self._cancel_refill_worker()
        else:
            self.config.enabled = True
            rem = self._paused_remaining_seconds
            if rem <= 0:
                rem = self.config.interval_minutes * 60
            self._next_fire_at = now + timedelta(seconds=rem)
            self._next_refill_check_at = now + timedelta(seconds=3)
        self.storage.save_config(self.config)
        state_text = "đã bật lại" if self.config.enabled else "đã tạm dừng"
        self._set_transient_status(f"Hẹn giờ tự động {state_text}.")
        self._refresh_header_and_controls()

    def _on_source_changed(self) -> None:
        mode = str(self.source_combo.currentData() or "offline")
        self.config.source_mode = mode
        self.storage.save_config(self.config)
        self._config_generation += 1
        self._cancel_refill_worker()
        self._next_refill_check_at = datetime.now() + timedelta(seconds=2)
        self._refresh_pool_summary_cache()
        self._set_transient_status(
            f"Đã chuyển nguồn sang: {SOURCE_LABELS.get(mode, mode)}."
        )
        if mode == "llama_cpp":
            self._maybe_start_pool_refill()
        self._update_footer_text()

    def trigger_quote(self, manual: bool = True) -> None:
        """Deliver a quote in 0ms from Rolling Pool (AI mode) or OfflineArcProvider."""
        now = datetime.now()
        if manual:
            self._reset_deadline(now)

        quote = self.orchestrator.generate_next(config=self.config, now=now)
        self._on_quote_ready(quote)

        if self.config.source_mode == "llama_cpp":
            self._refresh_pool_summary_cache()
            self._maybe_start_pool_refill(now=now)
            self._update_footer_text()

    def _on_quote_ready(self, quote: QuoteResult) -> None:
        self._display_quote(quote)
        ok, err = send_desktop_notification(quote, self.config)

        if not ok and self.tray is not None:
            self.tray.showMessage(
                quote.notification_title,
                quote.text,
                self.tray.MessageIcon.NoIcon,
                self.config.notify_timeout_ms,
            )

        notes: list[str] = []
        if quote.fallback_reason == "pool_empty_refilling":
            notes.append("Kho AI đang nạp nền — tạm dùng Offline")
        elif quote.fallback_reason == "gguf_model_missing":
            notes.append("Chưa có .gguf — tạm dùng Offline")
        elif quote.fallback_reason:
            notes.append(f"Dự phòng Offline ({quote.fallback_reason})")
        if not ok and err:
            notes.append(f"notify-send lỗi: {err}")
        if notes:
            self._set_transient_status(" · ".join(notes))

        self._refresh_history_view()
        self._refresh_header_and_controls()

    def _toggle_favorite_for_quote(self, quote: QuoteResult) -> None:
        if quote.record_id is None:
            return
        new_state = self.storage.toggle_favorite(quote.record_id)
        quote.is_favorite = new_state
        if self._current_quote is not None and self._current_quote.record_id == quote.record_id:
            self._current_quote.is_favorite = new_state
            self._refresh_icons()
        self._refresh_history_view()

    def _toggle_current_favorite(self) -> None:
        if self._current_quote is None or self._current_quote.record_id is None:
            return
        self._toggle_favorite_for_quote(self._current_quote)

    def _copy_text_to_clipboard(self, text: str, update_button: bool = True) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return
        clipboard.setText(text)
        if update_button:
            self._copy_feedback_active = True
            self._refresh_icons()
            self._copy_reset_timer.start()
        self._set_transient_status("Đã sao chép câu vào clipboard.")

    def _copy_current_quote(self) -> None:
        if self._current_quote is None:
            return
        self._copy_text_to_clipboard(self._current_quote.text, update_button=True)

    def _reset_copy_button(self) -> None:
        self._copy_feedback_active = False
        self._refresh_icons()

    def _open_settings(self) -> None:
        dialog = SettingsDialog(
            config=self.config,
            app_root=self.app_root,
            pool_counts_fn=lambda cfg: self.orchestrator.get_pool_status(cfg),
            on_refill_now=self.start_manual_pool_refill,
            on_clear_pool=self.clear_quote_pool,
            is_refilling_fn=self._is_refilling,
            parent=self,
        )
        if dialog.exec() == SettingsDialog.DialogCode.Accepted:
            old_interval = self.config.interval_minutes
            old_ai_key = (
                self.config.source_mode,
                self.config.gguf_model_path,
                self.config.gguf_threads,
            )
            self.config = dialog.result_config()
            self.storage.save_config(self.config)
            if self.config.interval_minutes != old_interval:
                self._reset_deadline()
            idx = self.source_combo.findData(self.config.source_mode)
            if idx >= 0:
                self.source_combo.blockSignals(True)
                self.source_combo.setCurrentIndex(idx)
                self.source_combo.blockSignals(False)
            self._set_transient_status("Đã lưu cài đặt.")
            new_ai_key = (
                self.config.source_mode,
                self.config.gguf_model_path,
                self.config.gguf_threads,
            )
            if new_ai_key != old_ai_key or self.config.source_mode != "llama_cpp":
                self._config_generation += 1
                self._cancel_refill_worker()
            self._refresh_pool_summary_cache()
            self._next_refill_check_at = datetime.now() + timedelta(seconds=2)
            self._refresh_header_and_controls()
            if self.config.source_mode == "llama_cpp":
                self._maybe_start_pool_refill()

    def show_and_focus(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._refresh_header_and_controls()

    def toggle_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_and_focus()

    def _shutdown_workers(self) -> None:
        self._quitting = True
        app_instance = QApplication.instance()
        if isinstance(app_instance, QApplication):
            try:
                app_instance.paletteChanged.disconnect(self._on_palette_changed)
            except TypeError:
                pass
        for timer_attr in (
            "_tick_timer",
            "_copy_reset_timer",
            "_status_reset_timer",
            "_search_debounce_timer",
        ):
            timer = getattr(self, timer_attr, None)
            if timer is not None:
                timer.stop()
        if self._refill_worker is not None and self._refill_worker.isRunning():
            self._refill_worker.cancel()
            self._refill_worker.wait(5000)

    def quit_application(self) -> None:
        self._shutdown_workers()
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._quitting or self.tray is None or not self.tray.isVisible():
            event.accept()
            return
        event.ignore()
        self.hide()
        self._set_transient_status("Đang chạy nền trên khay hệ thống.")
