"""Unit tests for LlamaCppProvider lifecycle, flags, and error recovery."""

from __future__ import annotations

import os
import stat
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core.context import build_context
from core.providers.base import ProviderError
from core.providers.llama_cpp import LlamaCppProvider


def _make_context():
    now = datetime(2026, 12, 31, 15, 0)
    return build_context(now=now, recent_quotes=[])


class TestLlamaCppLifecycle(unittest.TestCase):
    def _make_script(self, directory: Path, name: str, body: str) -> Path:
        path = directory / name
        path.write_text(f"#!/usr/bin/env python3\n{body}\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def test_auto_threads_separate_physical_generation_from_batch_eval(self) -> None:
        provider = LlamaCppProvider(threads=0)
        with patch("core.providers.llama_cpp.detect_physical_cpu_cores", return_value=(2, 4)):
            self.assertEqual(provider.resolve_threads(), (2, 3))
            cmd = provider.build_command(
                binary=Path("/tmp/llama-completion"),
                model=Path("/tmp/model.gguf"),
                prompt="hello",
            )
            self.assertEqual(cmd[cmd.index("-t") + 1], "2")
            self.assertEqual(cmd[cmd.index("-tb") + 1], "3")

        with patch("core.providers.llama_cpp.detect_physical_cpu_cores", return_value=(4, 4)):
            self.assertEqual(provider.resolve_threads(), (4, 4))

        with patch("core.providers.llama_cpp.detect_physical_cpu_cores", return_value=(1, 1)):
            self.assertEqual(provider.resolve_threads(), (1, 1))

        explicit = LlamaCppProvider(threads=6)
        self.assertEqual(explicit.resolve_threads(), (6, 6))

    def test_build_command_uses_ctx_768_lightweight_flags_without_newline_stop(self) -> None:
        provider = LlamaCppProvider()
        cmd = provider.build_command(
            binary=Path("/tmp/llama-completion"),
            model=Path("/tmp/model.gguf"),
            prompt="hello",
        )
        ctx_idx = cmd.index("-c")
        self.assertEqual(cmd[ctx_idx + 1], "768")
        b_idx = cmd.index("-b")
        self.assertEqual(cmd[b_idx + 1], "512")
        ub_idx = cmd.index("-ub")
        self.assertEqual(cmd[ub_idx + 1], "256")
        n_idx = cmd.index("-n")
        self.assertEqual(cmd[n_idx + 1], "80")
        fit_idx = cmd.index("-fit")
        self.assertEqual(cmd[fit_idx + 1], "off")
        self.assertIn("--no-repack", cmd)
        prio_idx = cmd.index("--prio")
        self.assertEqual(cmd[prio_idx + 1], "-1")
        self.assertEqual(cmd[cmd.index("--temp") + 1], "0.72")
        self.assertEqual(cmd[cmd.index("--top-p") + 1], "0.88")
        self.assertEqual(cmd[cmd.index("--repeat-penalty") + 1], "1.08")
        self.assertEqual(cmd[cmd.index("--min-p") + 1], "0.10")
        self.assertEqual(cmd[cmd.index("--dry-multiplier") + 1], "0.4")
        self.assertEqual(cmd[cmd.index("--dry-allowed-length") + 1], "3")
        # -r "\n" breaks -cnv chat templates ending in "<start_of_turn>model\n"
        self.assertNotIn("-r", cmd)

    def test_legacy_binary_rejecting_modern_flags_falls_back_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            model = tmp_dir / "model.gguf"
            model.write_bytes(b"GGUF")
            script = self._make_script(
                tmp_dir,
                "fake_legacy_llama",
                (
                    "import sys\n"
                    "if '-fit' in sys.argv or '--no-repack' in sys.argv:\n"
                    "    sys.stderr.write('error: invalid argument: -fit\\n')\n"
                    "    sys.exit(1)\n"
                    "print('Bản binary cũ vẫn chạy mượt sau khi tự động lùi cờ tham số.')\n"
                ),
            )
            provider = LlamaCppProvider(
                model_path=str(model),
                binary_path=script,
                use_prompt_cache=False,
            )
            quote = provider.generate(_make_context())
            self.assertIn("lùi cờ tham số", quote.text)
            self.assertFalse(provider._use_modern_flags)

    def test_legacy_binary_rejecting_dry_sampler_falls_back_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            model = tmp_dir / "model.gguf"
            model.write_bytes(b"GGUF")
            script = self._make_script(
                tmp_dir,
                "fake_no_dry_llama",
                (
                    "import sys\n"
                    "if '--dry-multiplier' in sys.argv or '--min-p' in sys.argv:\n"
                    "    sys.stderr.write('error: unknown argument: --dry-multiplier\\n')\n"
                    "    sys.exit(1)\n"
                    "print('Bản binary chưa có bộ lấy mẫu mới vẫn chạy ổn định.')\n"
                ),
            )
            provider = LlamaCppProvider(
                model_path=str(model),
                binary_path=script,
                use_prompt_cache=False,
            )
            quote = provider.generate(_make_context())
            self.assertIn("ổn định", quote.text)
            self.assertFalse(provider._use_modern_flags)

    def test_cancel_event_stops_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            model = tmp_dir / "model.gguf"
            model.write_bytes(b"GGUF")
            script = self._make_script(
                tmp_dir,
                "fake_slow_llama",
                "import time\ntime.sleep(30)\n",
            )
            provider = LlamaCppProvider(
                model_path=str(model),
                binary_path=script,
                timeout_seconds=10.0,
                use_prompt_cache=False,
            )
            cancel = threading.Event()
            timer = threading.Timer(0.25, cancel.set)
            timer.start()
            try:
                with self.assertRaises(ProviderError) as ctx:
                    provider.generate(_make_context(), cancel_event=cancel)
                self.assertIn("llama_cancelled", str(ctx.exception))
            finally:
                timer.cancel()

    def test_timeout_raises_provider_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            model = tmp_dir / "model.gguf"
            model.write_bytes(b"GGUF")
            script = self._make_script(
                tmp_dir,
                "fake_timeout_llama",
                "import time\ntime.sleep(10)\n",
            )
            provider = LlamaCppProvider(
                model_path=str(model),
                binary_path=script,
                timeout_seconds=0.3,
                use_prompt_cache=False,
            )
            with self.assertRaises(ProviderError) as ctx:
                provider.generate(_make_context())
            self.assertIn("llama_timeout", str(ctx.exception))

    def test_recovers_when_prompt_cache_corrupt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            model = tmp_dir / "model.gguf"
            model.write_bytes(b"GGUF")
            cache_dir = tmp_dir / "runtime"
            cache_dir.mkdir()
            script = self._make_script(
                tmp_dir,
                "fake_cache_llama",
                (
                    "import sys\n"
                    "if '--prompt-cache' in sys.argv:\n"
                    "    sys.stderr.write('corrupt cache\\n')\n"
                    "    sys.exit(1)\n"
                    "print('Chiều nay bộ nhớ đệm đã hỏng nhưng câu triết lý vẫn về kịp lúc.')\n"
                ),
            )
            provider = LlamaCppProvider(
                model_path=str(model),
                binary_path=script,
                timeout_seconds=5.0,
                use_prompt_cache=True,
            )
            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(cache_dir)}):
                # Pre-create matching cache file so retry path is exercised
                from core.providers.llama_cpp import resolve_prompt_cache_path

                ctx = _make_context()
                cache_file = resolve_prompt_cache_path(
                    model.resolve(),
                    provider.ctx_size,
                    ctx.time_slot,
                )
                assert cache_file is not None
                cache_file.write_bytes(b"CORRUPT")

                quote = provider.generate(ctx)
                self.assertIn("về kịp lúc", quote.text)
                self.assertFalse(cache_file.exists())

    def test_per_slot_prompt_cache_readonly_reuse_and_stale_cleanup(self) -> None:
        from core.providers.llama_cpp import resolve_prompt_cache_path

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            model = tmp_dir / "model.gguf"
            model.write_bytes(b"GGUF")
            cache_dir = tmp_dir / "runtime"
            (cache_dir / "deskocrates").mkdir(parents=True)
            stale = cache_dir / "deskocrates" / "kv-deadbeef0000-morning.cache"
            stale.write_bytes(b"OLD_MODEL")
            args_log = tmp_dir / "args.log"

            script = self._make_script(
                tmp_dir,
                "fake_ro_cache_llama",
                (
                    "import json, pathlib, sys\n"
                    f"with pathlib.Path({str(args_log)!r}).open('a', encoding='utf-8') as fh:\n"
                    "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                    "if '--prompt-cache' in sys.argv and '--prompt-cache-ro' not in sys.argv:\n"
                    "    idx = sys.argv.index('--prompt-cache')\n"
                    "    pathlib.Path(sys.argv[idx + 1]).write_bytes(b'KV_SESSION_DATA')\n"
                    "print('Buổi chiều uống ngụm nước lọc rồi nhìn màn hình tiếp tục suy tư.')\n"
                ),
            )
            provider = LlamaCppProvider(
                model_path=str(model),
                binary_path=script,
                timeout_seconds=5.0,
                use_prompt_cache=True,
            )
            morning_ctx = build_context(now=datetime(2026, 12, 31, 9, 0), recent_quotes=[])
            afternoon_ctx = build_context(now=datetime(2026, 12, 31, 15, 0), recent_quotes=[])

            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(cache_dir)}):
                morning_cache = resolve_prompt_cache_path(
                    model.resolve(), provider.ctx_size, "morning"
                )
                afternoon_cache = resolve_prompt_cache_path(
                    model.resolve(), provider.ctx_size, "afternoon"
                )
                assert morning_cache is not None and afternoon_cache is not None
                self.assertNotEqual(morning_cache, afternoon_cache)
                # Stale model cache removed while active slot caches coexist
                self.assertFalse(stale.exists())

                # 1st morning run (cold) -> writes cache without --prompt-cache-ro
                provider.generate(morning_ctx)
                self.assertTrue(morning_cache.is_file())

                # 1st afternoon run (cold) -> writes afternoon cache without deleting morning cache
                provider.generate(afternoon_ctx)
                self.assertTrue(morning_cache.is_file())
                self.assertTrue(afternoon_cache.is_file())

                # 2nd morning run (warm) -> reuses morning cache with --prompt-cache-ro
                provider.generate(morning_ctx)

                recorded = args_log.read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(recorded), 3)
                self.assertNotIn("--prompt-cache-ro", recorded[0])
                self.assertNotIn("--prompt-cache-ro", recorded[1])
                self.assertIn("--prompt-cache-ro", recorded[2])

    def test_recovers_when_warm_prompt_cache_produces_empty_output(self) -> None:
        from core.providers.llama_cpp import resolve_prompt_cache_path

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            model = tmp_dir / "model.gguf"
            model.write_bytes(b"GGUF")
            cache_dir = tmp_dir / "runtime"
            cache_dir.mkdir()
            script = self._make_script(
                tmp_dir,
                "fake_empty_cache_llama",
                (
                    "import sys\n"
                    "if '--prompt-cache' in sys.argv:\n"
                    "    print('[end of text]')\n"
                    "    sys.exit(0)\n"
                    "print('Bộ nhớ đệm cũ trả rỗng nhưng hệ thống đã tự làm mới thành công.')\n"
                ),
            )
            provider = LlamaCppProvider(
                model_path=str(model),
                binary_path=script,
                timeout_seconds=5.0,
                use_prompt_cache=True,
            )
            ctx = _make_context()
            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(cache_dir)}):
                cache_file = resolve_prompt_cache_path(
                    model.resolve(), provider.ctx_size, ctx.time_slot
                )
                assert cache_file is not None
                cache_file.write_bytes(b"STALE_SESSION")

                quote = provider.generate(ctx)
                self.assertIn("tự làm mới thành công", quote.text)
                self.assertFalse(cache_file.exists())


if __name__ == "__main__":
    unittest.main()


class TestModelFingerprint(unittest.TestCase):
    def test_fingerprint_ignores_directory_but_tracks_name_size_mtime(self) -> None:
        from core.providers.llama_cpp import compute_model_fingerprint

        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a"
            b = Path(tmp) / "b"
            a.mkdir()
            b.mkdir()
            f1 = a / "m.gguf"
            f2 = b / "m.gguf"
            f1.write_bytes(b"x" * 10)
            f2.write_bytes(b"x" * 10)
            os.utime(f1, (1000, 1000))
            os.utime(f2, (1000, 1000))
            self.assertEqual(compute_model_fingerprint(f1), compute_model_fingerprint(f2))

            os.utime(f2, (2000, 2000))
            self.assertNotEqual(compute_model_fingerprint(f1), compute_model_fingerprint(f2))

            f3 = a / "other.gguf"
            f3.write_bytes(b"x" * 10)
            os.utime(f3, (1000, 1000))
            self.assertNotEqual(compute_model_fingerprint(f1), compute_model_fingerprint(f3))
