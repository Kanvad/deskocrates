"""Unit tests for AppImage packaging helpers."""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_BUILD_SCRIPT = (
    Path(__file__).resolve().parent.parent / "packaging" / "appimage" / "build_appimage.py"
)
_SPEC = importlib.util.spec_from_file_location("deskocrates_build_appimage", _BUILD_SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_BUILD_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_BUILD_MOD)

read_project_version = _BUILD_MOD.read_project_version
write_sha256_file = _BUILD_MOD.write_sha256_file
is_excluded_lib = _BUILD_MOD.is_excluded_lib


class TestPackaging(unittest.TestCase):
    def test_is_excluded_lib_skips_host_fontconfig_and_cpp_runtime(self) -> None:
        for host_lib in (
            "libfontconfig.so.1",
            "libexpat.so.1",
            "libfreetype.so.6",
            "libuuid.so.1",
            "libz.so.1",
            "libstdc++.so.6",
            "libgcc_s.so.1",
        ):
            self.assertTrue(is_excluded_lib(host_lib), f"Expected excluded: {host_lib}")

        for bundled_lib in ("libQt6Gui.so.6", "libxcb-cursor.so.0", "libdbus-1.so.3"):
            self.assertFalse(is_excluded_lib(bundled_lib), f"Expected bundled: {bundled_lib}")

    def test_read_project_version_from_pyproject(self) -> None:
        version = read_project_version()
        self.assertRegex(version, r"^\d+\.\d+\.\d+")

    def test_write_sha256_file_matches_and_verifies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_appimage = root / "Deskocrates-x86_64.AppImage"
            fake_appimage.write_bytes(b"#!/bin/sh\necho deskocrates\n")
            fake_appimage.chmod(0o755)

            checksum_path = write_sha256_file(fake_appimage)
            self.assertEqual(checksum_path.name, "Deskocrates-x86_64.AppImage.sha256")
            self.assertTrue(checksum_path.is_file())

            expected_hex = hashlib.sha256(fake_appimage.read_bytes()).hexdigest()
            self.assertEqual(
                checksum_path.read_text(encoding="utf-8"),
                f"{expected_hex}  Deskocrates-x86_64.AppImage\n",
            )

            if shutil.which("sha256sum"):
                proc = subprocess.run(
                    ["sha256sum", "-c", checksum_path.name],
                    cwd=root,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
