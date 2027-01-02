"""Unit tests for notification escaping, AppImage env restoration, and single-instance lock."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import app as deskocrates_app
from ui import notifier


class TestNotifierAndLock(unittest.TestCase):
    def test_dbus_notification_escapes_html(self) -> None:
        captured: dict[str, object] = {}

        class _FakeInterface:
            def Notify(self, app_name, replaces_id, icon, summary, body, actions, hints, timeout):
                captured["body"] = body
                captured["actions"] = actions
                captured["hints"] = hints

        fake_dbus = types.SimpleNamespace(
            Byte=lambda v: v,
            UInt32=lambda v: v,
            Int32=lambda v: v,
            Array=lambda items, signature="": items,
            Dictionary=lambda d, signature="": d,
            SessionBus=lambda: types.SimpleNamespace(get_object=lambda *a, **kw: object()),
            Interface=lambda obj, iface: _FakeInterface(),
        )
        with patch.dict(sys.modules, {"dbus": fake_dbus}):
            ok, err = notifier._send_via_python_dbus(
                title="Test",
                body="A < B & C > D",
                urgency="normal",
                timeout_ms=5000,
            )
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(captured["body"], "A &lt; B &amp; C &gt; D")
        self.assertEqual(captured["actions"], [])
        self.assertEqual(
            captured["hints"],
            {"urgency": 1, "desktop-entry": "deskocrates"},
        )

    def test_notify_send_restores_host_ld_library_path(self) -> None:
        seen_env: dict[str, str] = {}

        def _fake_run(cmd, **kwargs):
            seen_env.update(kwargs.get("env") or {})
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with patch("shutil.which", return_value="/usr/bin/notify-send"), patch(
            "subprocess.run", side_effect=_fake_run
        ), patch.dict(
            os.environ,
            {
                "LD_LIBRARY_PATH": "/tmp/.mount_App/usr/lib",
                "DESKOCRATES_HOST_LD_LIBRARY_PATH": "/usr/local/lib",
            },
        ):
            ok, err = notifier._send_via_notify_send("Title", "Body", "normal", 5000)

        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(seen_env.get("LD_LIBRARY_PATH"), "/usr/local/lib")

    def test_single_instance_lock_preserves_existing_pid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "deskocrates.lock"
            first = deskocrates_app._acquire_single_instance_lock(lock_path)
            self.assertIsNotNone(first)
            try:
                expected_pid = lock_path.read_text(encoding="utf-8").strip()
                self.assertEqual(expected_pid, str(os.getpid()))

                second = deskocrates_app._acquire_single_instance_lock(lock_path)
                self.assertIsNone(second)
                # Lock content must NOT have been truncated by the second caller
                self.assertEqual(lock_path.read_text(encoding="utf-8").strip(), expected_pid)
            finally:
                assert first is not None
                first.close()

    def test_main_acquires_lock_before_initializing_storage(self) -> None:
        with patch.object(
            deskocrates_app, "_acquire_single_instance_lock", return_value=None
        ), patch.object(
            deskocrates_app, "_notify_existing_instance", return_value=True
        ), patch.object(
            deskocrates_app,
            "Storage",
            side_effect=AssertionError("Storage must not be initialized before lock"),
        ):
            rc = deskocrates_app.main([])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
