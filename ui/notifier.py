"""Native Linux / KDE Plasma notification sender (D-Bus primary, notify-send fallback)."""

from __future__ import annotations

import html
import logging
import os
import shutil
import subprocess

from core.models import AppConfig, QuoteResult

logger = logging.getLogger(__name__)

APP_DISPLAY_NAME = "Deskocrates"


def _send_via_python_dbus(
    title: str,
    body: str,
    urgency: str,
    timeout_ms: int,
) -> tuple[bool, str | None]:
    try:
        import dbus
    except ImportError:
        return False, "python-dbus không có sẵn"

    urgency_byte = dbus.Byte(0 if urgency == "low" else 1)
    try:
        bus = dbus.SessionBus()
        obj = bus.get_object(
            "org.freedesktop.Notifications",
            "/org/freedesktop/Notifications",
        )
        iface = dbus.Interface(obj, "org.freedesktop.Notifications")
        iface.Notify(
            APP_DISPLAY_NAME,
            dbus.UInt32(0),
            "",  # No external icon image
            title,
            html.escape(body, quote=False),
            dbus.Array([], signature="s"),
            dbus.Dictionary(
                {
                    "urgency": urgency_byte,
                    "desktop-entry": "deskocrates",
                },
                signature="sv",
            ),
            dbus.Int32(timeout_ms),
        )
        return True, None
    except Exception as exc:  # noqa: BLE001 - any D-Bus failure falls back to notify-send
        logger.debug("D-Bus notification failed: %s", exc)
        return False, f"dbus: {exc}"


def _send_via_notify_send(
    title: str,
    body: str,
    urgency: str,
    timeout_ms: int,
) -> tuple[bool, str | None]:
    notify_bin = shutil.which("notify-send")
    if not notify_bin:
        return False, "notify-send không có sẵn"

    cmd = [
        notify_bin,
        "--app-name",
        APP_DISPLAY_NAME,
        "--urgency",
        urgency,
        "--expire-time",
        str(timeout_ms),
        "--",
        title,
        body,
    ]
    env = os.environ.copy()
    if "DESKOCRATES_HOST_LD_LIBRARY_PATH" in env:
        host_ld = env["DESKOCRATES_HOST_LD_LIBRARY_PATH"]
        if host_ld:
            env["LD_LIBRARY_PATH"] = host_ld
        else:
            env.pop("LD_LIBRARY_PATH", None)

    try:
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
            env=env,
        )
        if proc.returncode == 0:
            return True, None
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return False, f"notify-send: {err}"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"notify-send: {exc}"


def send_desktop_notification(
    quote: QuoteResult,
    config: AppConfig,
) -> tuple[bool, str | None]:
    """Send a plain-text desktop notification via D-Bus first, falling back to notify-send."""
    urgency = config.notify_urgency if config.notify_urgency in {"low", "normal"} else "normal"
    timeout_ms = max(2000, min(30000, int(config.notify_timeout_ms)))

    ok, dbus_err = _send_via_python_dbus(
        title=quote.notification_title,
        body=quote.text,
        urgency=urgency,
        timeout_ms=timeout_ms,
    )
    if ok:
        return True, None

    ok, ns_err = _send_via_notify_send(
        title=quote.notification_title,
        body=quote.text,
        urgency=urgency,
        timeout_ms=timeout_ms,
    )
    if ok:
        return True, None

    errors = [e for e in (dbus_err, ns_err) if e]
    return False, " | ".join(errors) if errors else "Không gửi được thông báo"
