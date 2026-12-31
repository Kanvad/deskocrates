"""XDG autostart helper for KDE Plasma (~/.config/autostart)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


AUTOSTART_FILENAME = "triet-ly-notify.desktop"


def autostart_file_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "autostart" / AUTOSTART_FILENAME


def is_autostart_enabled() -> bool:
    return autostart_file_path().exists()


def set_autostart_enabled(enabled: bool, app_root: Path) -> None:
    target = autostart_file_path()
    if not enabled:
        if target.exists():
            target.unlink()
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    app_py = (app_root / "app.py").resolve()
    python_bin = sys.executable or "python3"
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Triet Ly Dung Gio\n"
        "Comment=Thong bao triet ly hai huoc dinh ky theo khung gio\n"
        f"Exec={python_bin} {app_py} --minimized\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )
    target.write_text(content, encoding="utf-8")
