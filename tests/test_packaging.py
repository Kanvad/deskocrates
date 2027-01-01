"""Unit tests for AppImage version reading and full .tar.gz release bundle creation."""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import stat
import subprocess
import sys
import tarfile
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

create_full_tar_bundle = _BUILD_MOD.create_full_tar_bundle
read_project_version = _BUILD_MOD.read_project_version


class TestPackagingBundle(unittest.TestCase):
    def test_read_project_version_from_pyproject(self) -> None:
        version = read_project_version()
        self.assertRegex(version, r"^\d+\.\d+\.\d+")

    def test_create_full_tar_bundle_layout_permissions_and_checksums(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_appimage = root / "Deskocrates-x86_64.AppImage"
            fake_appimage.write_bytes(b"#!/bin/sh\necho deskocrates\n")
            fake_appimage.chmod(0o755)

            fake_model = root / "deskocrates-q4_k_m.gguf"
            fake_model.write_bytes(b"GGUF\x03\x00\x00\x00" + b"\x42" * 2048)

            out_dir = root / "dist"
            bundle = create_full_tar_bundle(
                appimage_path=fake_appimage,
                model_path=fake_model,
                output_dir=out_dir,
                version="0.2.0",
                compresslevel=1,
            )
            self.assertEqual(bundle.name, "Deskocrates-0.2.0-linux-x86_64-full.tar.gz")
            self.assertTrue(bundle.is_file())

            top = "Deskocrates-0.2.0-linux-x86_64"
            with tarfile.open(bundle, "r:gz") as tar:
                members = {m.name: m for m in tar.getmembers()}
                self.assertIn(f"{top}/Deskocrates-x86_64.AppImage", members)
                self.assertIn(f"{top}/deskocrates.gguf", members)
                self.assertIn(f"{top}/README.txt", members)
                self.assertIn(f"{top}/SHA256SUMS.txt", members)
                self.assertEqual(
                    stat.S_IMODE(members[f"{top}/Deskocrates-x86_64.AppImage"].mode),
                    0o755,
                )
                extract_dir = root / "extracted"
                if sys.version_info >= (3, 12):
                    tar.extractall(extract_dir, filter="data")
                else:
                    tar.extractall(extract_dir)

            extracted_top = extract_dir / top
            sums_text = (extracted_top / "SHA256SUMS.txt").read_text(encoding="utf-8")
            lines = [line.strip() for line in sums_text.splitlines() if line.strip()]
            self.assertEqual(len(lines), 3)

            for line in lines:
                expected_hex, filename = line.split("  ", 1)
                actual_hex = hashlib.sha256((extracted_top / filename).read_bytes()).hexdigest()
                self.assertEqual(actual_hex, expected_hex)

            if shutil.which("sha256sum"):
                proc = subprocess.run(
                    ["sha256sum", "-c", "SHA256SUMS.txt"],
                    cwd=extracted_top,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
