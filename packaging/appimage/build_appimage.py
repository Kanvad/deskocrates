#!/usr/bin/env python3
"""Build a self-contained Deskocrates-x86_64.AppImage with bundled Python, PyQt6, and llama.cpp.

Note on .gguf weights:
The 1.0-1.6 GB .gguf model file is intentionally kept UNCOMPRESSED outside the AppImage
(either next to Deskocrates-x86_64.AppImage or in ~/.local/share/deskocrates/models/)
so Linux can mmap() weights directly into RAM without FUSE/SquashFS decompression overhead.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PKG_DIR = Path(__file__).resolve().parent
APPIMAGETOOL_VERSION = "1.9.0"
APPIMAGETOOL_URL = (
    f"https://github.com/AppImage/appimagetool/releases/download/"
    f"{APPIMAGETOOL_VERSION}/appimagetool-x86_64.AppImage"
)
APPIMAGETOOL_SHA256 = "46fdd785094c7f6e545b61afcfb0f3d98d8eab243f644b4b17698c01d06083d1"

# Low-level host glibc, C++ runtime, fontconfig, and GPU/display driver libraries
# excluded per AppImage excludelist so newer distros (Arch, Fedora, Ubuntu 24.04+)
# use their native Fontconfig cache/XML and Mesa/GLIBCXX drivers.
EXCLUDED_LIB_PREFIXES: tuple[str, ...] = (
    "linux-vdso.so",
    "ld-linux",
    "libc.so",
    "libm.so",
    "libdl.so",
    "librt.so",
    "libpthread.so",
    "libresolv.so",
    "libnss_",
    "libutil.so",
    "libanl.so",
    "libBrokenLocale.so",
    "libthread_db.so",
    "libstdc++.so",
    "libgcc_s.so",
    "libz.so",
    "libuuid.so",
    "libexpat.so",
    "libfontconfig.so",
    "libfreetype.so",
    "libGL.so",
    "libGLX.so",
    "libOpenGL.so",
    "libGLdispatch.so",
    "libEGL.so",
    "libvulkan.so",
    "libdrm.so",
    "libgbm.so",
    "libwayland-client.so",
    "libwayland-cursor.so",
    "libwayland-egl.so",
    "libX11.so",
    "libX11-xcb.so",
    "libxcb.so",
    "libXext.so",
    "libasound.so",
)

STDLIB_EXCLUDES: set[str] = {
    "site-packages",
    "__pycache__",
    "test",
    "tests",
    "idlelib",
    "tkinter",
    "turtledemo",
    "ensurepip",
    "venv",
    "pydoc_data",
    "lib2to3",
    "distutils",
}

PYQT6_MODULES: tuple[str, ...] = (
    "__init__.py",
    "sip",
    "QtCore",
    "QtGui",
    "QtWidgets",
    "QtDBus",
)

QT_PLUGINS_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "platforms": (
        "libqwayland.so",
        "libqxcb.so",
        "libqoffscreen.so",
        "libqminimal.so",
    ),
    "platformthemes": (
        "libqxdgdesktopportal.so",
    ),
    "wayland-decoration-client": (
        "libbradient.so",
    ),
    "wayland-graphics-integration-client": (
        "libqt-plugin-wayland-egl.so",
        "libshm-emulation-server.so",
    ),
    "wayland-shell-integration": (
        "libxdg-shell.so",
        "libwl-shell-plugin.so",
        "libfullscreen-shell-v1.so",
    ),
    "xcbglintegrations": (
        "libqxcb-egl-integration.so",
        "libqxcb-glx-integration.so",
    ),
    "imageformats": (
        "libqsvg.so",
    ),
}

_LDD_ARROW_RE = re.compile(r"^\s*(\S+)\s+=>\s+(\S+)\s+\(0x[0-9a-fA-F]+\)")


def is_excluded_lib(lib_name: str) -> bool:
    return any(lib_name.startswith(prefix) for prefix in EXCLUDED_LIB_PREFIXES)


def copy_clean_tree(src: Path, dst: Path) -> None:
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        dirs_exist_ok=True,
    )


def collect_ldd_dependencies(
    elf_paths: list[Path],
    extra_lib_dirs: list[Path] | None = None,
) -> dict[str, Path]:
    """Recursively collect shared libraries required by all bundled ELF binaries/plugins."""
    queue: list[Path] = [p for p in elf_paths if p.is_file()]
    visited_elfs: set[Path] = set()
    resolved_libs: dict[str, Path] = {}

    ldd_env = os.environ.copy()
    if extra_lib_dirs:
        valid_dirs = [str(d) for d in extra_lib_dirs if d.is_dir()]
        if valid_dirs:
            existing = ldd_env.get("LD_LIBRARY_PATH", "")
            ldd_env["LD_LIBRARY_PATH"] = ":".join(
                [*valid_dirs, existing] if existing else valid_dirs
            )

    while queue:
        target = queue.pop()
        real_target = target.resolve()
        if real_target in visited_elfs:
            continue
        visited_elfs.add(real_target)

        proc = subprocess.run(
            ["ldd", str(target)],
            check=False,
            capture_output=True,
            text=True,
            env=ldd_env,
        )
        if proc.returncode != 0:
            continue

        for line in proc.stdout.splitlines():
            match = _LDD_ARROW_RE.match(line)
            if not match:
                continue
            soname, dep_path_str = match.group(1), match.group(2)
            if dep_path_str == "not" or not dep_path_str.startswith("/"):
                continue
            if is_excluded_lib(soname):
                continue
            dep_path = Path(dep_path_str)
            if dep_path.is_file() and soname not in resolved_libs:
                resolved_libs[soname] = dep_path
                queue.append(dep_path)

    return resolved_libs


def _compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_sha256(path: Path, expected_hex: str) -> bool:
    return _compute_sha256(path).lower() == expected_hex.lower()


def read_project_version(pyproject_path: Path | None = None) -> str:
    """Read [project].version from pyproject.toml (Python 3.10+ compatible)."""
    target = pyproject_path if pyproject_path is not None else (REPO_ROOT / "pyproject.toml")
    text = target.read_text(encoding="utf-8")
    try:
        import tomllib  # type: ignore[import-not-found]

        data = tomllib.loads(text)
        version = str(data.get("project", {}).get("version", "")).strip()
        if version:
            return version
    except ModuleNotFoundError:
        pass
    match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
    return match.group(1).strip() if match else "0.0.0"


def write_sha256_file(target_path: Path) -> Path:
    """Write `<filename>.sha256` next to `target_path` in `sha256sum -c` format."""
    digest = _compute_sha256(target_path)
    checksum_path = target_path.with_name(f"{target_path.name}.sha256")
    checksum_path.write_text(f"{digest}  {target_path.name}\n", encoding="utf-8")
    return checksum_path


def locate_or_fetch_appimagetool(cache_dir: Path, explicit_tool: str = "") -> Path:
    if explicit_tool:
        p = Path(explicit_tool).expanduser().resolve()
        if p.is_file() and os.access(p, os.X_OK):
            return p
        raise FileNotFoundError(f"Không tìm thấy appimagetool tại: {p}")

    sys_tool = shutil.which("appimagetool")
    if sys_tool:
        return Path(sys_tool).resolve()

    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"appimagetool-{APPIMAGETOOL_VERSION}-x86_64.AppImage"
    if cached.is_file() and not _verify_sha256(cached, APPIMAGETOOL_SHA256):
        print(f"[build_appimage] SHA-256 của bản cache {cached.name} không khớp, sẽ tải lại...")
        cached.unlink(missing_ok=True)

    if not cached.is_file():
        print(f"[build_appimage] Đang tải appimagetool {APPIMAGETOOL_VERSION} từ {APPIMAGETOOL_URL} ...")
        tmp = cached.with_suffix(".download")
        urllib.request.urlretrieve(APPIMAGETOOL_URL, tmp)
        if not _verify_sha256(tmp, APPIMAGETOOL_SHA256):
            tmp.unlink(missing_ok=True)
            raise RuntimeError(
                f"Xác minh SHA-256 thất bại cho appimagetool {APPIMAGETOOL_VERSION}!"
            )
        tmp.replace(cached)
    cached.chmod(cached.stat().st_mode | stat.S_IEXEC)
    return cached


def render_app_png_icon(dest_png: Path, size: int = 256) -> None:
    """Render a crisp 256x256 PNG 'D' badge for AppImage .DirIcon metadata via Qt offscreen."""
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    code = (
        "import sys\n"
        "from PyQt6.QtCore import Qt\n"
        "from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter\n"
        "app = QGuiApplication([])\n"
        f"size = {int(size)}\n"
        "img = QImage(size, size, QImage.Format.Format_ARGB32)\n"
        "img.fill(Qt.GlobalColor.transparent)\n"
        "p = QPainter(img)\n"
        "p.setRenderHint(QPainter.RenderHint.Antialiasing, True)\n"
        "p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)\n"
        "p.setPen(Qt.PenStyle.NoPen)\n"
        "p.setBrush(QColor('#2d5a7b'))\n"
        "p.drawRoundedRect(16, 16, size - 32, size - 32, 48, 48)\n"
        "p.setPen(QColor('#ffffff'))\n"
        "p.setFont(QFont('Sans Serif', 136, QFont.Weight.Bold))\n"
        "p.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, 'D')\n"
        "p.end()\n"
        "img.save(sys.argv[1], 'PNG')\n"
    )
    subprocess.run([sys.executable, "-c", code, str(dest_png)], env=env, check=True)


def normalize_appdir_permissions(appdir: Path) -> None:
    """Ensure all files/dirs are world-readable and executables are 0755 for appimagetool."""
    for root, dirs, files in os.walk(appdir):
        root_path = Path(root)
        for d in dirs:
            dp = root_path / d
            if not dp.is_symlink():
                dp.chmod(0o755)
        for f in files:
            fp = root_path / f
            if fp.is_symlink():
                continue
            mode = fp.stat().st_mode
            if mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
                fp.chmod(0o755)
            else:
                fp.chmod(0o644)


def assemble_appdir(appdir: Path, llama_bin: Path) -> None:
    if appdir.exists():
        shutil.rmtree(appdir)
    appdir.mkdir(parents=True, exist_ok=True)

    # 1. Root AppImage metadata (AppRun, .desktop, PNG + SVG icon)
    apprun_dst = appdir / "AppRun"
    shutil.copy2(PKG_DIR / "AppRun", apprun_dst)
    apprun_dst.chmod(0o755)

    shutil.copy2(PKG_DIR / "deskocrates.desktop", appdir / "deskocrates.desktop")
    shutil.copy2(PKG_DIR / "deskocrates.svg", appdir / "deskocrates.svg")
    render_app_png_icon(appdir / "deskocrates.png", size=256)
    (appdir / ".DirIcon").symlink_to("deskocrates.png")

    # 2. Deskocrates application code + offline dataset + bundled llama-completion
    share_app = appdir / "usr" / "share" / "deskocrates"
    share_app.mkdir(parents=True, exist_ok=True)
    for rel_file in ("app.py", "LICENSE", "README.md"):
        src = REPO_ROOT / rel_file
        if src.is_file():
            shutil.copy2(src, share_app / rel_file)

    for rel_dir in ("core", "ui", "data"):
        copy_clean_tree(REPO_ROOT / rel_dir, share_app / rel_dir)

    bundled_bin_dir = share_app / "bin"
    bundled_bin_dir.mkdir(parents=True, exist_ok=True)
    bundled_llama = bundled_bin_dir / "llama-completion"
    shutil.copy2(llama_bin, bundled_llama)
    bundled_llama.chmod(bundled_llama.stat().st_mode | stat.S_IEXEC)

    # 3. Python interpreter + qt.conf + usr/bin/deskocrates launcher
    usr_bin = appdir / "usr" / "bin"
    usr_bin.mkdir(parents=True, exist_ok=True)
    py_exe = Path(sys.executable).resolve()
    bundled_py = usr_bin / "python3"
    shutil.copy2(py_exe, bundled_py)
    bundled_py.chmod(bundled_py.stat().st_mode | stat.S_IEXEC)

    launcher = usr_bin / "deskocrates"
    launcher.write_text(
        '#!/usr/bin/env bash\nexec "$(dirname "$0")/../../AppRun" "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC)

    (usr_bin / "qt.conf").write_text(
        "[Paths]\nPrefix = ..\nPlugins = lib/qt6/plugins\nLibraries = lib\n",
        encoding="utf-8",
    )

    # 4. Slim Python standard library
    py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
    host_stdlib = Path(os.__file__).resolve().parent
    dst_stdlib = appdir / "usr" / "lib" / py_ver
    dst_stdlib.mkdir(parents=True, exist_ok=True)

    for item in host_stdlib.iterdir():
        if item.name in STDLIB_EXCLUDES or item.name.startswith("config-"):
            continue
        if item.is_dir():
            copy_clean_tree(item, dst_stdlib / item.name)
        elif item.is_file() and not item.name.endswith((".pyc", ".pyo")):
            shutil.copy2(item, dst_stdlib / item.name)

    # 5. Selected site-packages: PyQt6 (core GUI/DBus modules only) + python-dbus
    import dbus  # type: ignore[import-not-found]
    import PyQt6  # type: ignore[import-not-found]

    dst_site = dst_stdlib / "site-packages"
    dst_pyqt = dst_site / "PyQt6"
    dst_pyqt.mkdir(parents=True, exist_ok=True)

    host_pyqt = Path(PyQt6.__file__).resolve().parent
    for mod_prefix in PYQT6_MODULES:
        for match in host_pyqt.glob(f"{mod_prefix}*"):
            if match.name.endswith((".pyi", ".pyc")):
                continue
            if match.is_file():
                shutil.copy2(match, dst_pyqt / match.name)

    host_dbus_dir = Path(dbus.__file__).resolve().parent
    copy_clean_tree(host_dbus_dir, dst_site / "dbus")
    host_site = host_dbus_dir.parent
    for binding_so in host_site.glob("_dbus*bindings*.so"):
        shutil.copy2(binding_so, dst_site / binding_so.name)

    # 6. Qt6 plugins (Wayland, XCB, offscreen, XDG desktop portal)
    from PyQt6.QtCore import QLibraryInfo

    host_plugins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
    dst_plugins = appdir / "usr" / "lib" / "qt6" / "plugins"
    for category, filenames in QT_PLUGINS_ALLOWLIST.items():
        src_cat = host_plugins / category
        if not src_cat.is_dir():
            continue
        dst_cat = dst_plugins / category
        dst_cat.mkdir(parents=True, exist_ok=True)
        for fname in filenames:
            fsrc = src_cat / fname
            if fsrc.is_file():
                shutil.copy2(fsrc, dst_cat / fname)

    # 7. Resolve and bundle shared library dependencies into usr/lib
    usr_lib = appdir / "usr" / "lib"
    usr_lib.mkdir(parents=True, exist_ok=True)

    elf_roots: list[Path] = [bundled_py, bundled_llama]
    elf_roots.extend(dst_stdlib.rglob("*.so"))
    elf_roots.extend(dst_stdlib.rglob("*.so.*"))
    elf_roots.extend(dst_plugins.rglob("*.so"))

    qt_libs_dir = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.LibrariesPath))
    deps = collect_ldd_dependencies(elf_roots, extra_lib_dirs=[qt_libs_dir])
    for soname, src_lib in sorted(deps.items()):
        dst_lib = usr_lib / soname
        if not dst_lib.exists():
            shutil.copy2(src_lib.resolve(), dst_lib)

    normalize_appdir_permissions(appdir)


def package_squashfs_appimage(
    appimagetool: Path,
    appdir: Path,
    output_path: Path,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()

    env = os.environ.copy()
    env["ARCH"] = "x86_64"
    # Allow appimagetool to run even in containers or restricted FUSE setups
    env["APPIMAGE_EXTRACT_AND_RUN"] = "1"

    cmd = [
        str(appimagetool),
        "--no-appstream",
        str(appdir),
        str(output_path),
    ]
    proc = subprocess.run(cmd, env=env, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"appimagetool thất bại với mã thoát {proc.returncode}")
    output_path.chmod(output_path.stat().st_mode | stat.S_IEXEC)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Đóng gói Deskocrates + binary llama.cpp thành AppImage gọn và/hoặc gói đầy đủ .tar.gz."
    )
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "dist" / "Deskocrates-x86_64.AppImage"),
        help="Đường dẫn file AppImage đầu ra.",
    )
    parser.add_argument(
        "--llama-bin",
        default=str(REPO_ROOT / "bin" / "llama-completion"),
        help="Đường dẫn tới binary llama-completion đã biên dịch.",
    )
    parser.add_argument(
        "--appimagetool",
        default="",
        help="Đường dẫn tùy chọn tới appimagetool-x86_64.AppImage.",
    )
    args = parser.parse_args()

    output_path = Path(args.output).expanduser().resolve()
    llama_bin = Path(args.llama_bin).expanduser().resolve()
    if not llama_bin.is_file():
        print("[build_appimage] Chưa có bin/llama-completion, đang gọi build_llama_bin.sh...")
        subprocess.run(["bash", str(PKG_DIR / "build_llama_bin.sh")], check=True)

    if not llama_bin.is_file():
        print(f"Lỗi: không tìm thấy binary llama-completion tại {llama_bin}", file=sys.stderr)
        return 1

    appdir = REPO_ROOT / "build" / "Deskocrates.AppDir"
    cache_dir = REPO_ROOT / "build" / "tools"

    print("[build_appimage] Đang gom AppDir (Python + PyQt6 + D-Bus + llama-completion)...")
    assemble_appdir(appdir=appdir, llama_bin=llama_bin)

    appimagetool = locate_or_fetch_appimagetool(
        cache_dir=cache_dir, explicit_tool=args.appimagetool
    )
    print(f"[build_appimage] Đang đóng gói AppImage bằng {appimagetool.name}...")
    package_squashfs_appimage(
        appimagetool=appimagetool, appdir=appdir, output_path=output_path
    )

    checksum_path = write_sha256_file(output_path)
    size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"[build_appimage] Hoàn tất! File AppImage: {output_path} ({size_mb:.1f} MiB)")
    print(f"[build_appimage] Checksum SHA-256: {checksum_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
