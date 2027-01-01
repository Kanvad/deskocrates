"""Settings dialog for interval, quiet hours, autostart, local GGUF AI, and Rolling Pool."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.models import AppConfig
from core.providers.llama_cpp import (
    default_cpu_threads,
    detect_physical_cpu_cores,
    resolve_gguf_model_path,
    resolve_llama_binary,
)
from ui.autostart import is_autostart_enabled, set_autostart_enabled

_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

SOURCE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("offline", "Offline Mạch (mặc định, 0ms)"),
    ("llama_cpp", "AI Nội bộ GGUF (100% offline, Rolling Pool)"),
)

URGENCY_OPTIONS: tuple[tuple[str, str], ...] = (
    ("normal", "Bình thường"),
    ("low", "Nhẹ (ít làm phiền)"),
)


class SettingsDialog(QDialog):
    """Plain-text settings dialog synchronized with AppConfig, Rolling Pool, and KDE autostart."""

    def __init__(
        self,
        config: AppConfig,
        app_root: Path,
        pool_counts_fn: Callable[[AppConfig], dict[str, int]] | None = None,
        on_refill_now: Callable[[AppConfig], bool] | None = None,
        on_clear_pool: Callable[[], int] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cài đặt - Deskocrates")
        self.setMinimumWidth(450)
        self._app_root = app_root
        self._config = AppConfig.from_dict(config.to_dict())
        self._pool_counts_fn = pool_counts_fn
        self._on_refill_now = on_refill_now
        self._on_clear_pool = on_clear_pool

        root_layout = QVBoxLayout(self)

        # --- General & Notification ---
        general_box = QGroupBox("Thông báo và Lịch chạy")
        general_form = QFormLayout(general_box)

        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 360)
        self.interval_spin.setSuffix(" phút")
        self.interval_spin.setValue(self._config.interval_minutes)
        general_form.addRow("Chu kỳ mặc định:", self.interval_spin)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(2, 30)
        self.timeout_spin.setSuffix(" giây")
        self.timeout_spin.setValue(max(2, self._config.notify_timeout_ms // 1000))
        general_form.addRow("Thời gian hiển thị popup:", self.timeout_spin)

        self.urgency_combo = QComboBox()
        for value, label in URGENCY_OPTIONS:
            self.urgency_combo.addItem(label, value)
        idx = self.urgency_combo.findData(self._config.notify_urgency)
        if idx >= 0:
            self.urgency_combo.setCurrentIndex(idx)
        general_form.addRow("Mức độ thông báo:", self.urgency_combo)

        self.quiet_check = QCheckBox("Bật giờ yên lặng (tạm ngưng bắn tự động)")
        self.quiet_check.setChecked(self._config.quiet_hours_enabled)
        general_form.addRow(self.quiet_check)

        self.quiet_start_edit = QLineEdit(self._config.quiet_start)
        self.quiet_start_edit.setPlaceholderText("23:00")
        general_form.addRow("Bắt đầu yên lặng (HH:MM):", self.quiet_start_edit)

        self.quiet_end_edit = QLineEdit(self._config.quiet_end)
        self.quiet_end_edit.setPlaceholderText("07:00")
        general_form.addRow("Kết thúc yên lặng (HH:MM):", self.quiet_end_edit)

        self.autostart_check = QCheckBox("Tự khởi động cùng KDE (thu gọn xuống khay hệ thống)")
        self.autostart_check.setChecked(is_autostart_enabled())
        general_form.addRow(self.autostart_check)

        root_layout.addWidget(general_box)

        # --- Local AI GGUF ---
        source_box = QGroupBox("Nguồn sinh câu (100% offline, tự dự phòng Offline Mạch)")
        source_form = QFormLayout(source_box)

        self.source_combo = QComboBox()
        for value, label in SOURCE_OPTIONS:
            self.source_combo.addItem(label, value)
        src_idx = self.source_combo.findData(self._config.source_mode)
        if src_idx >= 0:
            self.source_combo.setCurrentIndex(src_idx)
        self.source_combo.currentIndexChanged.connect(self._update_field_states)
        source_form.addRow("Chế độ nguồn:", self.source_combo)

        gguf_row_widget = QWidget(self)
        gguf_row = QHBoxLayout(gguf_row_widget)
        gguf_row.setContentsMargins(0, 0, 0, 0)
        gguf_row.setSpacing(6)
        self.gguf_path_edit = QLineEdit(self._config.gguf_model_path)
        self.gguf_path_edit.setPlaceholderText(
            "Để trống để tự tìm cạnh AppImage hoặc ~/.local/share/deskocrates/models"
        )
        self.gguf_path_edit.textChanged.connect(self._refresh_gguf_and_pool_status)
        self.gguf_browse_btn = QPushButton("Chọn...")
        self.gguf_browse_btn.clicked.connect(self._browse_gguf_file)
        gguf_row.addWidget(self.gguf_path_edit, 1)
        gguf_row.addWidget(self.gguf_browse_btn)
        source_form.addRow("Tệp model GGUF:", gguf_row_widget)

        _, logical_cores = detect_physical_cpu_cores()
        auto_threads = default_cpu_threads()
        self.gguf_threads_spin = QSpinBox()
        self.gguf_threads_spin.setRange(0, 64)
        self.gguf_threads_spin.setSpecialValueText(
            f"Tự động ({auto_threads}/{logical_cores} luồng)"
        )
        self.gguf_threads_spin.setValue(self._config.gguf_threads)
        source_form.addRow("Số luồng CPU GGUF:", self.gguf_threads_spin)

        self.gguf_status_label = QLabel("")
        self.gguf_status_label.setWordWrap(True)
        source_form.addRow("Trạng thái GGUF:", self.gguf_status_label)

        root_layout.addWidget(source_box)

        # --- Rolling Pool ---
        pool_box = QGroupBox("Kho câu AI dự trữ (Rolling Pool — tự dọn sau 7 ngày)")
        pool_form = QFormLayout(pool_box)

        self.pool_counts_label = QLabel("")
        self.pool_counts_label.setWordWrap(True)
        pool_form.addRow("Câu sẵn theo khung giờ:", self.pool_counts_label)

        self.pool_target_spin = QSpinBox()
        self.pool_target_spin.setRange(2, 15)
        self.pool_target_spin.setSuffix(" câu / khung giờ")
        self.pool_target_spin.setValue(self._config.pool_target_per_slot)
        pool_form.addRow("Số câu trữ mỗi khung giờ:", self.pool_target_spin)

        self.pool_battery_spin = QSpinBox()
        self.pool_battery_spin.setRange(0, 80)
        self.pool_battery_spin.setSingleStep(5)
        self.pool_battery_spin.setSuffix("%")
        self.pool_battery_spin.setSpecialValueText("0% (luôn nạp, không giới hạn pin)")
        self.pool_battery_spin.setValue(self._config.pool_min_battery_pct)
        pool_form.addRow("Ngưỡng pin tự nạp nền:", self.pool_battery_spin)

        pool_btn_widget = QWidget(self)
        pool_btn_row = QHBoxLayout(pool_btn_widget)
        pool_btn_row.setContentsMargins(0, 0, 0, 0)
        pool_btn_row.setSpacing(8)
        self.refill_now_btn = QPushButton("Nạp kho câu AI ngay")
        self.refill_now_btn.clicked.connect(self._handle_refill_now)
        self.clear_pool_btn = QPushButton("Xóa kho câu chờ")
        self.clear_pool_btn.clicked.connect(self._handle_clear_pool)
        pool_btn_row.addWidget(self.refill_now_btn)
        pool_btn_row.addWidget(self.clear_pool_btn)
        pool_form.addRow("Thao tác kho:", pool_btn_widget)

        self.pool_action_label = QLabel("")
        self.pool_action_label.setWordWrap(True)
        pool_form.addRow("", self.pool_action_label)

        root_layout.addWidget(pool_box)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Lưu")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root_layout.addWidget(buttons)

        self._update_field_states()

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

    def _refresh_gguf_and_pool_status(self) -> None:
        binary = resolve_llama_binary()
        model = resolve_gguf_model_path(self.gguf_path_edit.text().strip())
        bin_txt = f"Engine: {binary.name}" if binary else "Engine: chưa có bin/llama-completion"
        mod_txt = f"Model: {model.name}" if model else "Model: chưa tìm thấy tệp .gguf"
        self.gguf_status_label.setText(f"{bin_txt} | {mod_txt}")

        if self._pool_counts_fn is not None:
            counts = self._pool_counts_fn(self._build_preview_config())
            self.pool_counts_label.setText(
                f"Sáng: {counts.get('morning', 0)} | "
                f"Trưa: {counts.get('noon', 0)} | "
                f"Chiều: {counts.get('afternoon', 0)} | "
                f"Tối: {counts.get('evening', 0)}"
            )
        else:
            self.pool_counts_label.setText("Sáng: 0 | Trưa: 0 | Chiều: 0 | Tối: 0")

    def _update_field_states(self) -> None:
        mode = self.source_combo.currentData()
        gguf_on = mode == "llama_cpp"
        self.gguf_path_edit.setEnabled(gguf_on)
        self.gguf_browse_btn.setEnabled(gguf_on)
        self.gguf_threads_spin.setEnabled(gguf_on)
        self.gguf_status_label.setEnabled(gguf_on)
        self.pool_target_spin.setEnabled(gguf_on)
        self.pool_battery_spin.setEnabled(gguf_on)
        self.refill_now_btn.setEnabled(gguf_on and self._on_refill_now is not None)
        self.clear_pool_btn.setEnabled(self._on_clear_pool is not None)
        self._refresh_gguf_and_pool_status()

    def _handle_refill_now(self) -> None:
        if self._on_refill_now is None:
            return
        started = self._on_refill_now(self._build_preview_config())
        if started:
            self.pool_action_label.setText(
                "Đã bắt đầu nạp kho câu AI ở nền (bỏ qua ngưỡng pin)."
            )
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
        quiet_start = self.quiet_start_edit.text().strip() or "23:00"
        quiet_end = self.quiet_end_edit.text().strip() or "07:00"
        if not _HHMM_RE.match(quiet_start) or not _HHMM_RE.match(quiet_end):
            QMessageBox.warning(
                self,
                "Giờ yên lặng không hợp lệ",
                "Vui lòng nhập định dạng HH:MM từ 00:00 đến 23:59 (ví dụ: 23:00 và 07:00).",
            )
            return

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

        self.accept()

    def result_config(self) -> AppConfig:
        return self._config
