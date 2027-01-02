"""Unit tests for embedded LlamaCppProvider, GGUF discovery, and AppImage autostart."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core.context import build_context
from core.models import AppConfig
from core.providers.base import ProviderError, build_prompt
from core.providers.factory import create_ai_provider
from core.providers.llama_cpp import (
    LlamaCppProvider,
    resolve_gguf_model_path,
    resolve_llama_binary,
)
from ui.autostart import set_autostart_enabled


class TestLlamaCppProvider(unittest.TestCase):
    def test_app_config_accepts_llama_cpp_source_mode(self) -> None:
        cfg = AppConfig.from_dict(
            {
                "source_mode": "llama_cpp",
                "gguf_model_path": "/tmp/deskocrates.gguf",
                "gguf_threads": 2,
            }
        )
        self.assertEqual(cfg.source_mode, "llama_cpp")
        self.assertEqual(cfg.gguf_model_path, "/tmp/deskocrates.gguf")
        self.assertEqual(cfg.gguf_threads, 2)
        provider = create_ai_provider(cfg)
        self.assertIsInstance(provider, LlamaCppProvider)

    def test_unified_prompt_is_day_independent_and_shares_static_prefix(self) -> None:
        t1 = datetime(2027, 1, 1, 9, 0)
        t2 = datetime(2027, 1, 4, 10, 30)  # Different weekday
        ctx1 = build_context(now=t1, recent_quotes=[])
        ctx2 = build_context(now=t2, recent_quotes=["Câu một.", "Câu hai."])
        p1 = build_prompt(ctx1)
        p2 = build_prompt(ctx2)
        self.assertNotIn("Ngày:", p1)
        self.assertNotIn("Thời lượng ngồi máy:", p1)
        # Prefix up to the end of Giọng điệu bắt buộc must be 100% identical across days
        prefix1 = p1.split("Hãy mở")[0]
        prefix2 = p2.split("Các câu gần nhất")[0]
        self.assertEqual(prefix1, prefix2)
        # Only most recent 1 quote should be included
        self.assertIn("Câu một.", p2)
        self.assertNotIn("Câu hai.", p2)

        # Opening with a topic hint must still keep the exact same static KV-cache prefix
        ctx3 = build_context(
            now=t1,
            recent_quotes=[],
            topic_hint="tiếng ấm nước sôi đầu ngày",
        )
        p3 = build_prompt(ctx3)
        self.assertEqual(p3.split("Hãy mở")[0], prefix1)
        self.assertIn("tiếng ấm nước sôi đầu ngày", p3)

    def test_resolve_gguf_discovers_model_beside_appimage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            appimage_dir = Path(tmp) / "portable"
            appimage_dir.mkdir()
            fake_appimage = appimage_dir / "Deskocrates-x86_64.AppImage"
            fake_appimage.write_text("", encoding="utf-8")
            fake_model = appimage_dir / "deskocrates-q4_k_m.gguf"
            fake_model.write_bytes(b"GGUF")

            with patch.dict(
                os.environ,
                {
                    "APPIMAGE": str(fake_appimage),
                    "DESKOCRATES_MODEL_PATH": "",
                    "XDG_DATA_HOME": str(Path(tmp) / "empty_xdg"),
                },
                clear=False,
            ):
                found = resolve_gguf_model_path("")
                self.assertEqual(found, fake_model.resolve())

    def test_resolve_gguf_empty_path_ignores_other_locations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xdg = Path(tmp) / "xdg"
            (xdg / "deskocrates" / "models").mkdir(parents=True)
            (xdg / "deskocrates" / "models" / "x.gguf").write_bytes(b"GGUF")
            env = {
                "XDG_DATA_HOME": str(xdg),
                "DESKOCRATES_MODEL_PATH": "",
                "OWD": str(Path(tmp)),
            }
            with patch.dict(os.environ, env, clear=False):
                os.environ.pop("APPIMAGE", None)
                self.assertIsNone(resolve_gguf_model_path(""))

    def test_fake_llama_binary_executes_and_parses_single_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "llama-completion"
            fake_bin.write_text(
                "#!/usr/bin/env bash\n"
                "echo 'Ba giờ chiều là lúc não chuyển sang chế độ chờ nhưng tay vẫn di chuột rất nghiêm túc. [end of text]'\n",
                encoding="utf-8",
            )
            fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)

            fake_model = tmp_path / "test.gguf"
            fake_model.write_bytes(b"GGUF")

            self.assertEqual(resolve_llama_binary(fake_bin), fake_bin.resolve())

            provider = LlamaCppProvider(
                model_path=str(fake_model),
                binary_path=fake_bin,
                threads=2,
                use_prompt_cache=False,
            )
            now = datetime(2027, 1, 1, 15, 0)
            ctx = build_context(now=now, recent_quotes=[])
            quote = provider.generate(ctx)
            self.assertEqual(quote.source, "llama_cpp:test.gguf")
            self.assertIn("chế độ chờ", quote.text)
            self.assertNotIn("[end of text]", quote.text)

    def test_missing_model_raises_provider_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "llama-completion"
            fake_bin.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)

            provider = LlamaCppProvider(
                model_path=str(tmp_path / "does_not_exist.gguf"),
                binary_path=fake_bin,
            )
            now = datetime(2027, 1, 1, 9, 0)
            ctx = build_context(now=now, recent_quotes=[])
            with self.assertRaises(ProviderError):
                provider.generate(ctx)

    def test_autostart_uses_appimage_path_when_running_from_appimage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_appimage = tmp_path / "Deskocrates-x86_64.AppImage"
            fake_appimage.write_text("", encoding="utf-8")
            with patch.dict(
                os.environ,
                {
                    "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
                    "APPIMAGE": str(fake_appimage),
                },
                clear=False,
            ):
                set_autostart_enabled(True, tmp_path)
                desktop_file = tmp_path / "cfg" / "autostart" / "deskocrates.desktop"
                self.assertTrue(desktop_file.exists())
                text = desktop_file.read_text(encoding="utf-8")
                self.assertIn(f'Exec="{fake_appimage.resolve()}" --minimized', text)


if __name__ == "__main__":
    unittest.main()
