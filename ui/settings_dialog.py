"""Settings dialog for interval, quiet hours, autostart, and optional AI backends."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.models import AppConfig
from ui.autostart import is_autostart_enabled, set_autostart_enabled


SOURCE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("offline", "Offline Mạch (mặc định, 0ms)"),
    ("ollama", "Ollama Local (Hybrid, tự xả RAM)"),
    ("openai_compat", "API chuẩn OpenAI (Hybrid)"),
)

URGENCY_OPTIONS: tuple[tuple[str, str], ...] = (
    ("normal", "Bình thường"),
    ("low", "Nhẹ (ít làm phiền)"),
)


class SettingsDialog(QDialog):
    """Plain-text settings dialog synchronized with AppConfig and KDE autostart."""

    def __init__(
        self,
        config: AppConfig,
        app_root: Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cài đặt - Triết Lý Đúng Giờ")
        self.setMinimumWidth(420)
        self._app_root = app_root
        self._config = AppConfig.from_dict(config.to_dict())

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

        # --- Quote Source & AI ---
        source_box = QGroupBox("Nguồn sinh câu (tự động dự phòng Offline nếu lỗi)")
        source_form = QFormLayout(source_box)

        self.source_combo = QComboBox()
        for value, label in SOURCE_OPTIONS:
            self.source_combo.addItem(label, value)
        src_idx = self.source_combo.findData(self._config.source_mode)
        if src_idx >= 0:
            self.source_combo.setCurrentIndex(src_idx)
        self.source_combo.currentIndexChanged.connect(self._update_field_states)
        source_form.addRow("Chế độ nguồn:", self.source_combo)

        self.ollama_url_edit = QLineEdit(self._config.ollama_url)
        source_form.addRow("Ollama URL:", self.ollama_url_edit)

        self.ollama_model_edit = QLineEdit(self._config.ollama_model)
        source_form.addRow("Tên model Ollama:", self.ollama_model_edit)

        self.ollama_keep_alive_edit = QLineEdit(self._config.ollama_keep_alive)
        self.ollama_keep_alive_edit.setPlaceholderText("10s")
        source_form.addRow("Ollama keep_alive:", self.ollama_keep_alive_edit)

        self.api_url_edit = QLineEdit(self._config.api_base_url)
        source_form.addRow("API Base URL:", self.api_url_edit)

        self.api_model_edit = QLineEdit(self._config.api_model)
        source_form.addRow("API Model:", self.api_model_edit)

        self.api_key_edit = QLineEdit(self._config.api_key)
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Nhập API key nếu dùng chế độ API")
        source_form.addRow("API Key:", self.api_key_edit)

        root_layout.addWidget(source_box)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Lưu")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root_layout.addWidget(buttons)

        self._update_field_states()

    def _update_field_states(self) -> None:
        mode = self.source_combo.currentData()
        ollama_on = mode == "ollama"
        api_on = mode == "openai_compat"
        self.ollama_url_edit.setEnabled(ollama_on)
        self.ollama_model_edit.setEnabled(ollama_on)
        self.ollama_keep_alive_edit.setEnabled(ollama_on)
        self.api_url_edit.setEnabled(api_on)
        self.api_model_edit.setEnabled(api_on)
        self.api_key_edit.setEnabled(api_on)

    def _on_accept(self) -> None:
        self._config.interval_minutes = int(self.interval_spin.value())
        self._config.notify_timeout_ms = int(self.timeout_spin.value()) * 1000
        self._config.notify_urgency = str(self.urgency_combo.currentData() or "normal")
        self._config.quiet_hours_enabled = self.quiet_check.isChecked()
        self._config.quiet_start = self.quiet_start_edit.text().strip() or "23:00"
        self._config.quiet_end = self.quiet_end_edit.text().strip() or "07:00"
        self._config.source_mode = str(self.source_combo.currentData() or "offline")
        self._config.ollama_url = self.ollama_url_edit.text().strip() or "http://127.0.0.1:11434"
        self._config.ollama_model = self.ollama_model_edit.text().strip() or "triet-ly"
        self._config.ollama_keep_alive = self.ollama_keep_alive_edit.text().strip() or "10s"
        self._config.api_base_url = self.api_url_edit.text().strip()
        self._config.api_model = self.api_model_edit.text().strip()
        self._config.api_key = self.api_key_edit.text().strip()

        try:
            set_autostart_enabled(self.autostart_check.isChecked(), self._app_root)
        except OSError:
            pass

        self.accept()

    def result_config(self) -> AppConfig:
        return self._config
