"""Compact plain-text PyQt6 main window with 0ms delivery and background Rolling Pool refill."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QSpinBox,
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
from ui.tray import TrayController

SOURCE_LABELS: dict[str, str] = {
    "offline": "Offline Mạch",
    "llama_cpp": "AI Nội bộ (GGUF)",
}

REFILL_CHECK_INTERVAL_SECONDS = 30
REFILL_ERROR_BACKOFF_SECONDS = 300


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
    """Minimal plain-text desktop window synced with KDE System Tray."""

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
        self._refill_worker: _PoolRefillWorker | None = None
        self._config_generation: int = 0
        self._quitting = False

        now = datetime.now()
        self._next_fire_at: datetime = now + timedelta(minutes=self.config.interval_minutes)
        self._paused_remaining_seconds: int = self.config.interval_minutes * 60
        self._next_refill_check_at: datetime = now + timedelta(seconds=3)

        self.setWindowTitle("Deskocrates")
        self.setMinimumSize(420, 540)
        self.resize(440, 560)

        self._build_ui()
        self._connect_tray()
        self._load_initial_history()

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._on_second_tick)
        self._tick_timer.start()

        self._refresh_header_and_controls()
        app_instance = QApplication.instance()
        if app_instance is not None:
            app_instance.aboutToQuit.connect(self._shutdown_workers)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        # --- Top bar ---
        top_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        self.title_label = QLabel("Deskocrates")
        font = self.title_label.font()
        font.setPointSize(13)
        font.setBold(True)
        self.title_label.setFont(font)

        self.context_label = QLabel("")
        self.countdown_label = QLabel("")

        title_col.addWidget(self.title_label)
        title_col.addWidget(self.context_label)
        title_col.addWidget(self.countdown_label)
        top_row.addLayout(title_col, 1)

        self.settings_btn = QPushButton("Cài đặt")
        self.settings_btn.clicked.connect(self._open_settings)
        top_row.addWidget(self.settings_btn, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top_row)

        # --- Quote Card ---
        card = QFrame()
        card.setFrameShape(QFrame.Shape.StyledPanel)
        card.setFrameShadow(QFrame.Shadow.Plain)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(12, 12, 12, 12)
        card_layout.setSpacing(8)

        self.quote_label = QLabel("Bấm nút bên dưới hoặc chờ hết chu kỳ để nhận câu đầu tiên.")
        self.quote_label.setWordWrap(True)
        self.quote_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        q_font = self.quote_label.font()
        q_font.setPointSize(11)
        self.quote_label.setFont(q_font)
        card_layout.addWidget(self.quote_label)

        meta_row = QHBoxLayout()
        self.quote_meta_label = QLabel("")
        meta_row.addWidget(self.quote_meta_label, 1)

        self.fav_btn = QPushButton("Lưu")
        self.fav_btn.setEnabled(False)
        self.fav_btn.clicked.connect(self._toggle_current_favorite)
        meta_row.addWidget(self.fav_btn)

        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_current_quote)
        meta_row.addWidget(self.copy_btn)
        card_layout.addLayout(meta_row)

        layout.addWidget(card)

        # --- Primary Action Button ---
        self.trigger_btn = QPushButton("Bắn một câu ngay")
        self.trigger_btn.setMinimumHeight(38)
        self.trigger_btn.clicked.connect(lambda: self.trigger_quote(manual=True))
        layout.addWidget(self.trigger_btn)

        # --- Interval Controls ---
        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Chu kỳ:"))
        self._preset_buttons: dict[int, QPushButton] = {}
        for minutes in (15, 30, 45, 60):
            btn = QPushButton(f"{minutes}p")
            btn.setCheckable(True)
            btn.setMaximumWidth(48)
            btn.clicked.connect(lambda _checked=False, m=minutes: self.set_interval_minutes(m))
            interval_row.addWidget(btn)
            self._preset_buttons[minutes] = btn

        self.custom_interval_spin = QSpinBox()
        self.custom_interval_spin.setRange(1, 360)
        self.custom_interval_spin.setSuffix("p")
        self.custom_interval_spin.setValue(self.config.interval_minutes)
        self.custom_interval_spin.editingFinished.connect(
            lambda: self.set_interval_minutes(int(self.custom_interval_spin.value()))
        )
        interval_row.addWidget(self.custom_interval_spin)
        interval_row.addStretch(1)
        layout.addLayout(interval_row)

        # --- Pause & Source Row ---
        control_row = QHBoxLayout()
        self.pause_btn = QPushButton("Tạm dừng hẹn giờ")
        self.pause_btn.clicked.connect(self.toggle_enabled)
        control_row.addWidget(self.pause_btn)

        control_row.addWidget(QLabel("Nguồn:"))
        self.source_combo = QComboBox()
        for key, label in SOURCE_LABELS.items():
            self.source_combo.addItem(label, key)
        idx = self.source_combo.findData(self.config.source_mode)
        if idx >= 0:
            self.source_combo.setCurrentIndex(idx)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        control_row.addWidget(self.source_combo, 1)
        layout.addLayout(control_row)

        # --- Status line ---
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # --- History Section ---
        hist_header = QHBoxLayout()
        hist_header.addWidget(QLabel("Lịch sử gần đây"), 1)

        self.filter_all_btn = QPushButton("Tất cả")
        self.filter_all_btn.setCheckable(True)
        self.filter_all_btn.setChecked(True)
        self.filter_all_btn.clicked.connect(lambda: self._set_history_filter(False))
        hist_header.addWidget(self.filter_all_btn)

        self.filter_fav_btn = QPushButton("Đã lưu")
        self.filter_fav_btn.setCheckable(True)
        self.filter_fav_btn.clicked.connect(lambda: self._set_history_filter(True))
        hist_header.addWidget(self.filter_fav_btn)
        layout.addLayout(hist_header)

        self.history_list = QListWidget()
        self.history_list.itemClicked.connect(self._on_history_item_clicked)
        layout.addWidget(self.history_list, 1)

    def _connect_tray(self) -> None:
        if self.tray is None:
            return
        self.tray.trigger_now_requested.connect(lambda: self.trigger_quote(manual=True))
        self.tray.toggle_enabled_requested.connect(self.toggle_enabled)
        self.tray.interval_selected.connect(self.set_interval_minutes)
        self.tray.toggle_window_requested.connect(self.toggle_visibility)
        self.tray.quit_requested.connect(self.quit_application)

    def _load_initial_history(self) -> None:
        recent = self.storage.get_recent_quotes(limit=40, favorites_only=self._favorites_only)
        self._render_history_list(recent)
        if recent and self._current_quote is None:
            self._display_quote(recent[0])

    def _render_history_list(self, quotes: list[QuoteResult]) -> None:
        self.history_list.clear()
        for q in quotes:
            time_part = q.created_at[11:16] if len(q.created_at) >= 16 else q.created_at
            prefix = "[Lưu] " if q.is_favorite else ""
            preview = q.text if len(q.text) <= 78 else q.text[:75] + "..."
            item = QListWidgetItem(f"{time_part}  {prefix}{preview}")
            item.setData(Qt.ItemDataRole.UserRole, q)
            self.history_list.addItem(item)

    def _display_quote(self, quote: QuoteResult) -> None:
        self._current_quote = quote
        self.quote_label.setText(quote.text)

        time_part = quote.created_at[11:16] if len(quote.created_at) >= 16 else ""
        meta_parts = [p for p in (time_part, quote.notification_title) if p]
        if quote.beat_index and quote.beat_total:
            meta_parts.append(f"Nhịp {quote.beat_index}/{quote.beat_total}")
        if quote.arc_title:
            meta_parts.append(quote.arc_title)
        self.quote_meta_label.setText(" | ".join(meta_parts))

        self.fav_btn.setEnabled(quote.record_id is not None)
        self.fav_btn.setText("Đã lưu" if quote.is_favorite else "Lưu")
        self.copy_btn.setEnabled(True)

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

    def _refresh_header_and_controls(self) -> None:
        now = datetime.now()
        remaining = self._remaining_seconds(now)
        countdown_str = self._format_countdown(remaining)

        if self.isVisible() and not self.isMinimized():
            slot = resolve_time_slot(now)
            voice = VOICE_PROFILES[slot]
            self.context_label.setText(f"{voice.label} - {voice.tone_summary}")

            if not self.config.enabled:
                self.countdown_label.setText("Hẹn giờ tự động: Đang tạm dừng")
                self.pause_btn.setText("Tiếp tục hẹn giờ")
            elif is_in_quiet_hours(now, self.config):
                self.countdown_label.setText(
                    f"Đang trong giờ yên lặng ({self.config.quiet_start} - {self.config.quiet_end})"
                )
                self.pause_btn.setText("Tạm dừng hẹn giờ")
            else:
                self.countdown_label.setText(f"Thông báo kế tiếp sau: {countdown_str}")
                self.pause_btn.setText("Tạm dừng hẹn giờ")

            for minutes, btn in self._preset_buttons.items():
                btn.setChecked(minutes == self.config.interval_minutes)

            if self.custom_interval_spin.value() != self.config.interval_minutes:
                self.custom_interval_spin.blockSignals(True)
                self.custom_interval_spin.setValue(self.config.interval_minutes)
                self.custom_interval_spin.blockSignals(False)

        if self.tray is not None:
            self.tray.update_state(
                enabled=self.config.enabled,
                interval_minutes=self.config.interval_minutes,
                countdown_text=self._format_tray_countdown(remaining),
            )

    def _on_second_tick(self) -> None:
        now = datetime.now()
        if self.config.enabled:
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
        if self._refill_worker is not None and self._refill_worker.isRunning():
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
        return True

    def start_manual_pool_refill(self, override_config: AppConfig | None = None) -> bool:
        """Start a manual full-pool refill across all 4 slots (bypasses battery guard)."""
        if self._quitting:
            return False
        if self._refill_worker is not None and self._refill_worker.isRunning():
            self.status_label.setText("Kho câu AI đang được nạp ở nền...")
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
                self.status_label.setText("Chưa tìm thấy tệp model .gguf để nạp kho câu AI.")
            else:
                self.status_label.setText("Kho câu AI cả 4 khung giờ đã đầy.")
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
        self.status_label.setText("Đang nạp kho câu AI dự trữ ở nền...")
        return True

    def clear_quote_pool(self) -> int:
        self._cancel_refill_worker()
        removed = self.storage.clear_pool()
        self.status_label.setText(f"Đã xóa {removed} câu chờ trong kho dự trữ AI.")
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
        if error_msg and error_msg != "cancelled":
            self._next_refill_check_at = now + timedelta(seconds=REFILL_ERROR_BACKOFF_SECONDS)
            if manual:
                if added > 0:
                    self.status_label.setText(
                        f"Đã nạp {added} câu AI mới trước khi dừng ({error_msg})."
                    )
                else:
                    self.status_label.setText(f"Không thể nạp kho câu AI: {error_msg}")
            return

        if manual:
            counts = self.orchestrator.get_pool_status(self.config, now=now)
            total = sum(counts.values())
            self.status_label.setText(
                f"Đã nạp xong {added} câu AI mới (tổng kho dự trữ: {total} câu)."
            )
        elif added > 0:
            counts = self.orchestrator.get_pool_status(self.config, now=now)
            total = sum(counts.values())
            self.status_label.setText(
                f"Đã nạp nền thêm {added} câu AI (kho dự trữ hiện có {total} câu)."
            )

    def set_interval_minutes(self, minutes: int) -> None:
        clamped = max(1, min(360, int(minutes)))
        self.config.interval_minutes = clamped
        self.storage.save_config(self.config)
        self._reset_deadline()
        self.status_label.setText(f"Đã đặt chu kỳ thông báo: mỗi {clamped} phút.")
        self._refresh_header_and_controls()

    def toggle_enabled(self) -> None:
        now = datetime.now()
        if self.config.enabled:
            self._paused_remaining_seconds = self._remaining_seconds(now)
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
        self.status_label.setText(f"Hẹn giờ tự động {state_text}.")
        self._refresh_header_and_controls()

    def _on_source_changed(self) -> None:
        mode = str(self.source_combo.currentData() or "offline")
        self.config.source_mode = mode
        self.storage.save_config(self.config)
        self._config_generation += 1
        self._cancel_refill_worker()
        self._next_refill_check_at = datetime.now() + timedelta(seconds=2)
        self.status_label.setText(
            f"Đã chuyển nguồn sinh câu sang: {SOURCE_LABELS.get(mode, mode)}."
        )
        if mode == "llama_cpp":
            self._maybe_start_pool_refill()

    def trigger_quote(self, manual: bool = True) -> None:
        """Deliver a quote in 0ms from Rolling Pool (AI mode) or OfflineArcProvider."""
        now = datetime.now()
        if manual:
            self._reset_deadline(now)

        quote = self.orchestrator.generate_next(config=self.config, now=now)
        self._on_quote_ready(quote)

        if self.config.source_mode == "llama_cpp":
            self._maybe_start_pool_refill(now=now)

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
            notes.append("Kho câu AI đang nạp nền — tạm dùng Offline Mạch")
        elif quote.fallback_reason == "gguf_model_missing":
            notes.append("Chưa có tệp .gguf — tạm dùng Offline Mạch")
        elif quote.fallback_reason:
            notes.append(f"Tự dự phòng Offline ({quote.fallback_reason})")
        if not ok and err:
            notes.append(f"notify-send lỗi: {err}")
        self.status_label.setText(" | ".join(notes) if notes else "Đã gửi thông báo.")

        recent = self.storage.get_recent_quotes(limit=40, favorites_only=self._favorites_only)
        self._render_history_list(recent)
        self._refresh_header_and_controls()

    def _toggle_current_favorite(self) -> None:
        if self._current_quote is None or self._current_quote.record_id is None:
            return
        new_state = self.storage.toggle_favorite(self._current_quote.record_id)
        self._current_quote.is_favorite = new_state
        self.fav_btn.setText("Đã lưu" if new_state else "Lưu")
        recent = self.storage.get_recent_quotes(limit=40, favorites_only=self._favorites_only)
        self._render_history_list(recent)

    def _copy_current_quote(self) -> None:
        if self._current_quote is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._current_quote.text)
            self.status_label.setText("Đã sao chép câu vào clipboard.")

    def _set_history_filter(self, favorites_only: bool) -> None:
        self._favorites_only = favorites_only
        self.filter_all_btn.setChecked(not favorites_only)
        self.filter_fav_btn.setChecked(favorites_only)
        recent = self.storage.get_recent_quotes(limit=40, favorites_only=favorites_only)
        self._render_history_list(recent)

    def _on_history_item_clicked(self, item: QListWidgetItem) -> None:
        quote = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(quote, QuoteResult):
            self._display_quote(quote)

    def _open_settings(self) -> None:
        dialog = SettingsDialog(
            config=self.config,
            app_root=self.app_root,
            pool_counts_fn=lambda cfg: self.orchestrator.get_pool_status(cfg),
            on_refill_now=self.start_manual_pool_refill,
            on_clear_pool=self.clear_quote_pool,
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
            self.status_label.setText("Đã lưu cài đặt.")
            new_ai_key = (
                self.config.source_mode,
                self.config.gguf_model_path,
                self.config.gguf_threads,
            )
            if new_ai_key != old_ai_key or self.config.source_mode != "llama_cpp":
                self._config_generation += 1
                self._cancel_refill_worker()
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
        if hasattr(self, "_tick_timer"):
            self._tick_timer.stop()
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
        self.status_label.setText("Đang chạy nền trên khay hệ thống.")
