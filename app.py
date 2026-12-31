#!/usr/bin/env python3
"""Entry point for Triết Lý Đúng Giờ (KDE Plasma PyQt6 desktop notifier)."""

from __future__ import annotations

import argparse
import fcntl
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import TextIO

from core.orchestrator import QuoteOrchestrator
from core.providers.factory import create_ai_provider
from core.storage import Storage
from ui.notifier import send_desktop_notification


APP_ROOT = Path(__file__).resolve().parent


def _acquire_single_instance_lock() -> TextIO | None:
    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
    lock_path = runtime_dir / f"triet-ly-notify-{os.getuid()}.lock"
    handle = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.write(str(os.getpid()))
        handle.flush()
        return handle
    except OSError:
        handle.close()
        return None


def _run_once(storage: Storage, orchestrator: QuoteOrchestrator) -> int:
    config = storage.load_config()
    quote = orchestrator.generate_next(config=config, now=datetime.now())
    ok, err = send_desktop_notification(quote, config)
    print(f"[{quote.notification_title}] {quote.text}")
    if not ok:
        print(f"Cảnh báo gửi thông báo: {err}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ứng dụng thông báo triết lý hài hước định kỳ theo khung giờ."
    )
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Khởi chạy thu gọn trên khay hệ thống KDE.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Bắn ngay một thông báo rồi thoát (tiện cho phím tắt hoặc cron/systemd).",
    )
    args = parser.parse_args(argv)

    storage = Storage()
    orchestrator = QuoteOrchestrator(
        storage=storage,
        ai_provider_factory=create_ai_provider,
    )

    if args.once:
        return _run_once(storage, orchestrator)

    lock_handle = _acquire_single_instance_lock()
    if lock_handle is None:
        print("Triết Lý Đúng Giờ đang chạy sẵn ở chế độ nền.")
        return 0

    from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

    from ui.main_window import MainWindow
    from ui.tray import TrayController

    app = QApplication(sys.argv)
    app.setApplicationName("Triết Lý Đúng Giờ")
    app.setQuitOnLastWindowClosed(False)

    tray: TrayController | None = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = TrayController()
        tray.show()

    window = MainWindow(
        storage=storage,
        orchestrator=orchestrator,
        app_root=APP_ROOT,
        tray=tray,
    )
    if not args.minimized or tray is None:
        window.show()

    try:
        return app.exec()
    finally:
        lock_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
