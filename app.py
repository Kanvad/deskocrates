#!/usr/bin/env python3
"""Entry point for Deskocrates (KDE Plasma PyQt6 desktop notifier)."""

from __future__ import annotations

import argparse
import fcntl
import os
import socket
import sys
from datetime import datetime
from pathlib import Path
from typing import TextIO

from core.orchestrator import QuoteOrchestrator
from core.providers.factory import create_ai_provider
from core.storage import Storage
from ui.notifier import send_desktop_notification

APP_ROOT = Path(__file__).resolve().parent


def _runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))


def _default_lock_path() -> Path:
    return _runtime_dir() / f"deskocrates-{os.getuid()}.lock"


def _default_socket_path() -> Path:
    return _runtime_dir() / f"deskocrates-{os.getuid()}.sock"


def _acquire_single_instance_lock(lock_path: Path | None = None) -> TextIO | None:
    target = lock_path or _default_lock_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(target, os.O_CREAT | os.O_RDWR, 0o600)
    handle = os.fdopen(fd, "r+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.seek(0)
        handle.truncate(0)
        handle.write(f"{os.getpid()}\n")
        handle.flush()
        return handle
    except OSError:
        handle.close()
        return None


def _notify_existing_instance(socket_path: Path | None = None) -> bool:
    target = socket_path or _default_socket_path()
    if not target.exists():
        return False
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    try:
        sock.connect(str(target))
        sock.sendall(b"SHOW\n")
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _create_activation_server(socket_path: Path) -> socket.socket | None:
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if socket_path.exists():
            socket_path.unlink()
    except OSError:
        return None

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(str(socket_path))
        os.chmod(socket_path, 0o600)
        server.listen(4)
        server.setblocking(False)
        return server
    except OSError:
        server.close()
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

    if args.once:
        storage = Storage()
        orchestrator = QuoteOrchestrator(
            storage=storage,
            ai_provider_factory=create_ai_provider,
        )
        return _run_once(storage, orchestrator)

    lock_handle = _acquire_single_instance_lock()
    if lock_handle is None:
        if _notify_existing_instance():
            print("Đã đánh thức cửa sổ Deskocrates đang chạy.")
        else:
            print("Deskocrates đang chạy sẵn ở chế độ nền.")
        return 0

    sock_path = _default_socket_path()
    activation_server: socket.socket | None = None
    notifier = None
    try:
        storage = Storage()
        orchestrator = QuoteOrchestrator(
            storage=storage,
            ai_provider_factory=create_ai_provider,
        )

        from PyQt6.QtCore import QSocketNotifier
        from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

        from ui.icons import build_app_icon
        from ui.main_window import MainWindow
        from ui.tray import TrayController

        app = QApplication(sys.argv)
        app.setApplicationName("Deskocrates")
        app.setDesktopFileName("deskocrates")
        app.setWindowIcon(build_app_icon(active=True))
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

        activation_server = _create_activation_server(sock_path)
        if activation_server is not None:
            def _on_activation() -> None:
                while True:
                    try:
                        conn, _ = activation_server.accept()
                    except BlockingIOError:
                        break
                    except OSError:
                        break
                    with conn:
                        conn.settimeout(0.2)
                        try:
                            data = conn.recv(64)
                        except OSError:
                            data = b""
                        if b"SHOW" in data:
                            window.show_and_focus()

            notifier = QSocketNotifier(
                activation_server.fileno(),
                QSocketNotifier.Type.Read,
                app,
            )
            notifier.activated.connect(_on_activation)

        if not args.minimized or tray is None:
            window.show()

        return app.exec()
    finally:
        if notifier is not None:
            notifier.setEnabled(False)
        if activation_server is not None:
            activation_server.close()
            try:
                sock_path.unlink(missing_ok=True)
            except OSError:
                pass
        lock_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
