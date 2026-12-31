"""Native Linux / KDE Plasma notification sender (plain text, no external icons)."""

from __future__ import annotations

import shutil
import subprocess

from core.models import AppConfig, QuoteResult


APP_DISPLAY_NAME = "Triết Lý Đúng Giờ"


def send_desktop_notification(
    quote: QuoteResult,
    config: AppConfig,
) -> tuple[bool, str | None]:
    """Send a plain-text desktop notification via notify-send without external icons."""
    notify_bin = shutil.which("notify-send")
    if not notify_bin:
        return False, "notify-send không có sẵn trên hệ thống"

    urgency = config.notify_urgency if config.notify_urgency in {"low", "normal"} else "normal"
    timeout_ms = str(max(2000, min(30000, int(config.notify_timeout_ms))))
    cmd = [
        notify_bin,
        "--app-name",
        APP_DISPLAY_NAME,
        "--urgency",
        urgency,
        "--expire-time",
        timeout_ms,
        "--",
        quote.notification_title,
        quote.text,
    ]
    try:
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return True, None
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return False, err
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
