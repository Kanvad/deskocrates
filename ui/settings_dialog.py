"""Tabbed settings dialog for schedule, quiet hours, autostart, local GGUF AI, and Rolling Pool."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QTime, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from core.context import TIME_SLOTS
from core.models import AppConfig
from core.providers.llama_cpp import (
    resolve_gguf_model_path,
    resolve_llama_binary,
)
from ui.autostart import is_autostart_enabled, set_autostart_enabled
from ui.theme import SLOT_SHORT_LABELS
from ui.widgets import CleanComboBox, SlotPoolBar, SmoothActivityBar

SOURCE_OPTIONS: tuple[tuple[str, str, str], ...] = (
    (
        "offline",
        "Offline Mạch (mặc định, 0ms)",
        "Dùng 100 mạch biên soạn sẵn (400 câu), 0% CPU, phản hồi tức thì.",
    ),
    (
        "llama_cpp",
        "AI Nội bộ GGUF (Rolling Pool)",
        "Sinh câu mới ở nền bằng model .gguf cục bộ, tự dự phòng Offline khi kho rỗng.",
    ),
)

URGENCY_OPTIONS: tuple[tuple[str, str], ...] = (
    ("normal", "Bình thường"),
    ("low", "Nhẹ (ít làm phiền)"),
)


def _parse_qtime(value: str, fallback_hour: int, fallback_minute: int) -> QTime:
    parsed = QTime.fromString(value.strip(), "HH:mm")
    if parsed.isValid():
        return parsed
    return QTime(fallback_hour, fallback_minute)


def _set_badge_state(label: QLabel, text: str, state: str) -> None:
    """Apply semantic badge objectName ('ok', 'warn', 'err') and re-polish style."""
    target_name = {
        "ok": "StatusBadgeOk",
        "warn": "StatusBadgeWarn",
    }.get(state, "StatusBadgeErr")
    label.setText(text)
    if label.objectName() != target_name:
        label.setObjectName(target_name)
        style = label.style()
        if style is not None:
            style.unpolish(label)
            style.polish(label)


class SettingsDialog(QDialog):
    """Tabbed settings dialog synchronized with AppConfig, Rolling Pool, and KDE autostart."""

    def __init__(
        self,
        config: AppConfig,
        app_root: Path,
        pool_counts_fn: Callable[[AppConfig], dict[str, int]] | None = None,
        on_refill_now: Callable[[AppConfig], bool] | None = None,
        on_clear_pool: Callable[[], int] | None = None,
        is_refilling_fn: Callable[[], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cài đặt - Deskocrates")
        self.setMinimumWidth(470)
        self._app_root = app_root
        self._config = AppConfig.from_dict(config.to_dict())
        self._pool_counts_fn = pool_counts_fn
        self._on_refill_now = on_refill_now
        self._on_clear_pool = on_clear_pool
        self._is_refilling_fn = is_refilling_fn
        self._was_refilling = False

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 14, 14, 14)
        root_layout.setSpacing(12)
        root_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("SettingsTabs")
        self.tabs.addTab(self._build_general_tab(), "Chung && Lịch chạy")
        self.tabs.addTab(self._build_ai_pool_tab(), "AI Nội bộ && Kho câu dự trữ")
        root_layout.addWidget(self.tabs, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if save_btn is not None:
            save_btn.setText("Lưu")
        if cancel_btn is not None:
            cancel_btn.setText("Hủy")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root_layout.addWidget(buttons)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1500)
        self._poll_timer.timeout.connect(self._on_poll_refill)

        self._update_quiet_time_state()
        self._update_field_states()
        self._sync_refill_indicator()
        if self._is_refilling_fn is not None:
            self._poll_timer.start()

    def _build_general_tab(self) -> QWidget:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(10)

        schedule_box = QGroupBox("Thông báo && Chu kỳ")
        schedule_form = QFormLayout(schedule_box)
        schedule_form.setSpacing(9)

        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 360)
        self.interval_spin.setSuffix(" phút")
        self.interval_spin.setValue(self._config.interval_minutes)
        schedule_form.addRow("Chu kỳ mặc định:", self.interval_spin)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(2, 30)
        self.timeout_spin.setSuffix(" giây")
        self.timeout_spin.setValue(max(2, self._config.notify_timeout_ms // 1000))
        schedule_form.addRow("Thời gian hiển thị popup:", self.timeout_spin)

        self.urgency_combo = CleanComboBox()
        self.urgency_combo.setObjectName("CompactCombo")
        for value, label in URGENCY_OPTIONS:
            self.urgency_combo.addItem(label, value)
        idx = self.urgency_combo.findData(self._config.notify_urgency)
        if idx >= 0:
            self.urgency_combo.setCurrentIndex(idx)
        schedule_form.addRow("Mức độ thông báo:", self.urgency_combo)

        layout.addWidget(schedule_box)

        quiet_box = QGroupBox("Giờ yên lặng")
        quiet_layout = QVBoxLayout(quiet_box)
        quiet_layout.setSpacing(8)

        self.quiet_check = QCheckBox("Tạm ngưng bắn tự động trong khung giờ yên lặng")
        self.quiet_check.setChecked(self._config.quiet_hours_enabled)
        self.quiet_check.toggled.connect(self._update_quiet_time_state)
        quiet_layout.addWidget(self.quiet_check)

        time_row = QHBoxLayout()
        time_row.setSpacing(8)
        time_row.addWidget(QLabel("Từ:"))
        self.quiet_start_edit = QTimeEdit(_parse_qtime(self._config.quiet_start, 23, 0))
        self.quiet_start_edit.setDisplayFormat("HH:mm")
        self.quiet_start_edit.setMinimumWidth(84)
        time_row.addWidget(self.quiet_start_edit)

        time_row.addSpacing(8)
        time_row.addWidget(QLabel("Đến:"))
        self.quiet_end_edit = QTimeEdit(_parse_qtime(self._config.quiet_end, 7, 0))
        self.quiet_end_edit.setDisplayFormat("HH:mm")
        self.quiet_end_edit.setMinimumWidth(84)
        time_row.addWidget(self.quiet_end_edit)
        time_row.addStretch(1)
        quiet_layout.addLayout(time_row)

        hint = QLabel("Hỗ trợ khung giờ qua đêm (ví dụ: từ 23:00 đến 07:00).")
        hint.setObjectName("MutedHint")
        quiet_layout.addWidget(hint)

        layout.addWidget(quiet_box)

        sys_box = QGroupBox("Hệ thống")
        sys_layout = QVBoxLayout(sys_box)
        self.autostart_check = QCheckBox("Tự khởi động cùng KDE (thu gọn xuống khay hệ thống)")
        self.autostart_check.setChecked(is_autostart_enabled())
        sys_layout.addWidget(self.autostart_check)
        layout.addWidget(sys_box)

        layout.addStretch(1)
        return tab

    def _build_ai_pool_tab(self) -> QWidget:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(10)

        self._build_source_group(layout)
        self._build_pool_group(layout)
        self._build_advanced_group(layout)

        layout.addStretch(1)
        return tab

    def _build_source_group(self, layout: QVBoxLayout) -> None:
        source_box = QGroupBox("Nguồn sinh câu (100% offline)")
        source_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        source_layout = QVBoxLayout(source_box)
        source_layout.setSpacing(8)

        source_form = QFormLayout()
        source_form.setSpacing(8)
        self.source_combo = CleanComboBox()
        self.source_combo.setObjectName("CompactCombo")
        for value, label, _desc in SOURCE_OPTIONS:
            self.source_combo.addItem(label, value)
        src_idx = self.source_combo.findData(self._config.source_mode)
        if src_idx >= 0:
            self.source_combo.setCurrentIndex(src_idx)
        self.source_combo.currentIndexChanged.connect(self._update_field_states)
        source_form.addRow("Chế độ nguồn:", self.source_combo)

        self.source_desc_label = QLabel("")
        self.source_desc_label.setObjectName("MutedHint")
        self.source_desc_label.setWordWrap(True)
        source_form.addRow("", self.source_desc_label)

        gguf_row_widget = QWidget(self)
        gguf_row = QHBoxLayout(gguf_row_widget)
        gguf_row.setContentsMargins(0, 0, 0, 0)
        gguf_row.setSpacing(6)
        self.gguf_path_edit = QLineEdit(self._config.gguf_model_path)
        self.gguf_path_edit.setPlaceholderText("Để trống để tự tìm model .gguf cạnh AppImage")
        self.gguf_path_edit.textChanged.connect(self._refresh_gguf_and_pool_status)
        self.gguf_browse_btn = QPushButton("Chọn...")
        self.gguf_browse_btn.clicked.connect(self._browse_gguf_file)
        gguf_row.addWidget(self.gguf_path_edit, 1)
        gguf_row.addWidget(self.gguf_browse_btn)
        source_form.addRow("Tệp model GGUF:", gguf_row_widget)
        source_layout.addLayout(source_form)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(8)
        self.engine_badge = QLabel("Engine: ...")
        self.model_badge = QLabel("Model: ...")
        badge_row.addWidget(self.engine_badge)
        badge_row.addWidget(self.model_badge)
        badge_row.addStretch(1)
        source_layout.addLayout(badge_row)

        layout.addWidget(source_box)

    def _build_pool_group(self, layout: QVBoxLayout) -> None:
        pool_box = QGroupBox("Kho câu dự trữ (tự dọn sau 7 ngày)")
        pool_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        pool_layout = QVBoxLayout(pool_box)
        pool_layout.setContentsMargins(10, 10, 10, 10)
        pool_layout.setSpacing(6)

        self.pool_bars: dict[str, SlotPoolBar] = {}
        for slot in TIME_SLOTS:
            bar = SlotPoolBar(slot, SLOT_SHORT_LABELS.get(slot, slot), pool_box)
            self.pool_bars[slot] = bar
            pool_layout.addWidget(bar)

        btn_row_widget = QWidget(pool_box)
        btn_row_widget.setMinimumHeight(34)
        btn_row = QHBoxLayout(btn_row_widget)
        btn_row.setSpacing(8)
        btn_row.setContentsMargins(0, 0, 0, 0)
        self.refill_now_btn = QPushButton("Nạp kho câu AI ngay")
        self.refill_now_btn.setFixedHeight(32)
        self.refill_now_btn.clicked.connect(self._handle_refill_now)
        self.clear_pool_btn = QPushButton("Xóa kho câu chờ")
        self.clear_pool_btn.setFixedHeight(32)
        self.clear_pool_btn.clicked.connect(self._handle_clear_pool)
        btn_row.addWidget(self.refill_now_btn)
        btn_row.addWidget(self.clear_pool_btn)
        btn_row.addStretch(1)
        pool_layout.addWidget(btn_row_widget)

        pool_layout.addSpacing(8)
        self.refill_progress = SmoothActivityBar(pool_box)
        self.refill_progress.set_running(False)
        pool_layout.addWidget(self.refill_progress)

        self.pool_action_label = QLabel("")
        self.pool_action_label.setObjectName("MutedHint")
        self.pool_action_label.setWordWrap(True)
        pool_layout.addWidget(self.pool_action_label)

        layout.addWidget(pool_box)

    def _build_advanced_group(self, layout: QVBoxLayout) -> None:
        adv_box = QGroupBox("Cấu hình nâng cao")
        adv_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        adv_form = QFormLayout(adv_box)
        adv_form.setSpacing(8)

        self.pool_target_spin = QSpinBox()
        self.pool_target_spin.setRange(2, 15)
        self.pool_target_spin.setSuffix(" câu / khung giờ")
        self.pool_target_spin.setValue(self._config.pool_target_per_slot)
        self.pool_target_spin.valueChanged.connect(self._refresh_gguf_and_pool_status)
        adv_form.addRow("Số câu trữ mỗi khung giờ:", self.pool_target_spin)

        self.pool_battery_spin = QSpinBox()
        self.pool_battery_spin.setRange(0, 80)
        self.pool_battery_spin.setSingleStep(5)
        self.pool_battery_spin.setSuffix("%")
        self.pool_battery_spin.setSpecialValueText("0% (luôn nạp, không giới hạn pin)")
        self.pool_battery_spin.setValue(self._config.pool_min_battery_pct)
        adv_form.addRow("Ngưỡng pin laptop tự nạp:", self.pool_battery_spin)

        self.gguf_threads_spin = QSpinBox()
        self.gguf_threads_spin.setRange(0, 64)
        self.gguf_threads_spin.setSpecialValueText("Tự động")
        self.gguf_threads_spin.setValue(self._config.gguf_threads)
        adv_form.addRow("Số luồng CPU GGUF:", self.gguf_threads_spin)

        layout.addWidget(adv_box)

    def _build_preview_config(self) -> AppConfig:
        preview = AppConfig.from_dict(self._config.to_dict())
        preview.source_mode = str(self.source_combo.currentData() or "offline")
        preview.gguf_model_path = self.gguf_path_edit.text().strip()
        preview.gguf_threads = int(self.gguf_threads_spin.value())
        preview.pool_target_per_slot = int(self.pool_target_spin.value())
        preview.pool_low_watermark = min(preview.pool_low_watermark, preview.pool_target_per_slot)
        preview.pool_min_battery_pct = int(self.pool_battery_spin.value())
        return preview

    def _browse_gguf_file(self) -> None:
        start_dir = str(Path.home())
        current = resolve_gguf_model_path(self.gguf_path_edit.text().strip())
        if current is not None:
            start_dir = str(current.parent)
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn tệp model GGUF",
            start_dir,
            "GGUF Models (*.gguf);;Tất cả tệp (*)",
        )
        if selected:
            self.gguf_path_edit.setText(selected)

    def _update_quiet_time_state(self) -> None:
        enabled = self.quiet_check.isChecked()
        self.quiet_start_edit.setEnabled(enabled)
        self.quiet_end_edit.setEnabled(enabled)

    def _refresh_gguf_and_pool_status(self) -> None:
        binary = resolve_llama_binary()
        model = resolve_gguf_model_path(self.gguf_path_edit.text().strip())

        if binary is not None:
            _set_badge_state(self.engine_badge, f"Engine: {binary.name}", "ok")
        else:
            _set_badge_state(self.engine_badge, "Engine: thiếu llama-completion", "err")

        if model is not None:
            _set_badge_state(self.model_badge, f"Model: {model.name}", "ok")
        else:
            _set_badge_state(self.model_badge, "Model: chưa có tệp .gguf", "warn")

        preview = self._build_preview_config()
        counts = (
            self._pool_counts_fn(preview)
            if self._pool_counts_fn is not None
            else {slot: 0 for slot in TIME_SLOTS}
        )
        for slot, bar in self.pool_bars.items():
            bar.set_values(
                count=counts.get(slot, 0),
                target=preview.pool_target_per_slot,
                low_watermark=preview.pool_low_watermark,
            )

    def _update_field_states(self) -> None:
        mode = str(self.source_combo.currentData() or "offline")
        gguf_on = mode == "llama_cpp"

        for value, _label, desc in SOURCE_OPTIONS:
            if value == mode:
                self.source_desc_label.setText(desc)
                break

        self.gguf_path_edit.setEnabled(gguf_on)
        self.gguf_browse_btn.setEnabled(gguf_on)
        self.gguf_threads_spin.setEnabled(gguf_on)
        self.pool_target_spin.setEnabled(gguf_on)
        self.pool_battery_spin.setEnabled(gguf_on)
        self.refill_now_btn.setEnabled(gguf_on and self._on_refill_now is not None)
        self.clear_pool_btn.setEnabled(self._on_clear_pool is not None)
        self._refresh_gguf_and_pool_status()

    def _sync_refill_indicator(self) -> None:
        refilling = bool(self._is_refilling_fn()) if self._is_refilling_fn is not None else False
        self.refill_progress.set_running(refilling)
        if refilling:
            self.refill_now_btn.setEnabled(False)
            if not self.pool_action_label.text():
                self.pool_action_label.setText("Đang nạp kho câu AI ở nền...")
        else:
            gguf_on = self.source_combo.currentData() == "llama_cpp"
            self.refill_now_btn.setEnabled(gguf_on and self._on_refill_now is not None)
            if self._was_refilling:
                self.pool_action_label.setText("Đã cập nhật kho câu dự trữ AI.")
        self._was_refilling = refilling

    def _on_poll_refill(self) -> None:
        self._refresh_gguf_and_pool_status()
        self._sync_refill_indicator()

    def _handle_refill_now(self) -> None:
        if self._on_refill_now is None:
            return
        started = self._on_refill_now(self._build_preview_config())
        if started:
            self.pool_action_label.setText(
                "Đang nạp kho câu AI ở nền (bỏ qua ngưỡng pin)..."
            )
            self.refill_progress.set_running(True)
            self.refill_now_btn.setEnabled(False)
            self._was_refilling = True
        else:
            self.pool_action_label.setText(
                "Kho câu đã đầy, đang nạp sẵn hoặc chưa tìm thấy tệp model .gguf."
            )
        self._refresh_gguf_and_pool_status()

    def _handle_clear_pool(self) -> None:
        if self._on_clear_pool is None:
            return
        removed = self._on_clear_pool()
        self.pool_action_label.setText(f"Đã xóa {removed} câu chờ khỏi kho dự trữ.")
        self._refresh_gguf_and_pool_status()

    def _on_accept(self) -> None:
        quiet_start = self.quiet_start_edit.time().toString("HH:mm")
        quiet_end = self.quiet_end_edit.time().toString("HH:mm")

        source_mode = str(self.source_combo.currentData() or "offline")
        pool_target = int(self.pool_target_spin.value())

        self._config.interval_minutes = int(self.interval_spin.value())
        self._config.notify_timeout_ms = int(self.timeout_spin.value()) * 1000
        self._config.notify_urgency = str(self.urgency_combo.currentData() or "normal")
        self._config.quiet_hours_enabled = self.quiet_check.isChecked()
        self._config.quiet_start = quiet_start
        self._config.quiet_end = quiet_end
        self._config.source_mode = source_mode
        self._config.gguf_model_path = self.gguf_path_edit.text().strip()
        self._config.gguf_threads = int(self.gguf_threads_spin.value())
        self._config.pool_target_per_slot = pool_target
        self._config.pool_low_watermark = min(self._config.pool_low_watermark, pool_target)
        self._config.pool_min_battery_pct = int(self.pool_battery_spin.value())

        try:
            set_autostart_enabled(self.autostart_check.isChecked(), self._app_root)
        except OSError as exc:
            QMessageBox.warning(
                self,
                "Không thể cập nhật tự khởi động",
                f"Đã lưu các cài đặt khác nhưng không cập nhật được autostart KDE: {exc}",
            )

        self._poll_timer.stop()
        self.refill_progress.set_running(False)
        self.accept()

    def reject(self) -> None:
        self._poll_timer.stop()
        self.refill_progress.set_running(False)
        super().reject()

    def result_config(self) -> AppConfig:
        return self._config
