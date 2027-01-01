"""Settings dialog for interval, quiet hours, autostart, and optional AI backends."""

from __future__ import annotations

from pathlib import Path
import re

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
from core.providers.base import ProviderError, validate_http_url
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
    ("llama_cpp", "AI Nội bộ GGUF (nhúng sẵn, không cần Ollama)"),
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
        self.setWindowTitle("Cài đặt - Deskocrates")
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

        gguf_row_widget = QWidget(self)
        gguf_row = QHBoxLayout(gguf_row_widget)
        gguf_row.setContentsMargins(0, 0, 0, 0)
        gguf_row.setSpacing(6)
        self.gguf_path_edit = QLineEdit(self._config.gguf_model_path)
        self.gguf_path_edit.setPlaceholderText("Để trống để tự tìm cạnh AppImage hoặc ~/.local/share/deskocrates/models")
        self.gguf_path_edit.textChanged.connect(self._refresh_gguf_status)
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

    def _refresh_gguf_status(self) -> None:
        binary = resolve_llama_binary()
        model = resolve_gguf_model_path(self.gguf_path_edit.text().strip())
        bin_txt = f"Engine: {binary.name}" if binary else "Engine: chưa có bin/llama-completion"
        mod_txt = f"Model: {model.name}" if model else "Model: chưa tìm thấy tệp .gguf"
        self.gguf_status_label.setText(f"{bin_txt} | {mod_txt}")

    def _update_field_states(self) -> None:
        mode = self.source_combo.currentData()
        gguf_on = mode == "llama_cpp"
        ollama_on = mode == "ollama"
        api_on = mode == "openai_compat"
        self.gguf_path_edit.setEnabled(gguf_on)
        self.gguf_browse_btn.setEnabled(gguf_on)
        self.gguf_threads_spin.setEnabled(gguf_on)
        self.gguf_status_label.setEnabled(gguf_on)
        self.ollama_url_edit.setEnabled(ollama_on)
        self.ollama_model_edit.setEnabled(ollama_on)
        self.ollama_keep_alive_edit.setEnabled(ollama_on)
        self.api_url_edit.setEnabled(api_on)
        self.api_model_edit.setEnabled(api_on)
        self.api_key_edit.setEnabled(api_on)
        self._refresh_gguf_status()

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
        ollama_url = self.ollama_url_edit.text().strip() or "http://127.0.0.1:11434"
        api_base_url = self.api_url_edit.text().strip()

        if source_mode == "ollama":
            try:
                validate_http_url(ollama_url)
            except ProviderError:
                QMessageBox.warning(
                    self,
                    "Ollama URL không hợp lệ",
                    "Ollama URL phải bắt đầu bằng http:// hoặc https://.",
                )
                return

        if source_mode == "openai_compat":
            try:
                validate_http_url(api_base_url)
            except ProviderError:
                QMessageBox.warning(
                    self,
                    "API Base URL không hợp lệ",
                    "API Base URL phải bắt đầu bằng http:// hoặc https://.",
                )
                return

        self._config.interval_minutes = int(self.interval_spin.value())
        self._config.notify_timeout_ms = int(self.timeout_spin.value()) * 1000
        self._config.notify_urgency = str(self.urgency_combo.currentData() or "normal")
        self._config.quiet_hours_enabled = self.quiet_check.isChecked()
        self._config.quiet_start = quiet_start
        self._config.quiet_end = quiet_end
        self._config.source_mode = source_mode
        self._config.gguf_model_path = self.gguf_path_edit.text().strip()
        self._config.gguf_threads = int(self.gguf_threads_spin.value())
        self._config.ollama_url = ollama_url
        self._config.ollama_model = self.ollama_model_edit.text().strip() or "deskocrates"
        self._config.ollama_keep_alive = self.ollama_keep_alive_edit.text().strip() or "10s"
        self._config.api_base_url = api_base_url
        self._config.api_model = self.api_model_edit.text().strip()
        self._config.api_key = self.api_key_edit.text().strip()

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
