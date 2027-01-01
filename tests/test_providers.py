"""Unit tests for HTTP AI providers and LlamaCppProvider lifecycle/flags."""

from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import threading
import unittest
import urllib.error
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core.context import build_context
from core.providers.base import ProviderError
from core.providers.llama_cpp import LlamaCppProvider
from core.providers.ollama import OllamaProvider
from core.providers.openai_compat import OpenAICompatibleProvider


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_context():
    now = datetime(2026, 12, 31, 15, 0)
    return build_context(now=now, session_start=now, today_count=0, recent_quotes=[])


class TestHttpProviders(unittest.TestCase):
    def test_ollama_rejects_file_url_scheme(self) -> None:
        provider = OllamaProvider(base_url="file:///etc/passwd")
        with self.assertRaises(ProviderError) as ctx:
            provider.generate(_make_context())
        self.assertIn("invalid_url_scheme", str(ctx.exception))

    def test_openai_compat_rejects_file_url_scheme(self) -> None:
        provider = OpenAICompatibleProvider(
            base_url="file:///etc/passwd",
            model="gpt-test",
            api_key="secret",
        )
        with self.assertRaises(ProviderError) as ctx:
            provider.generate(_make_context())
        self.assertIn("invalid_url_scheme", str(ctx.exception))

    def test_ollama_generate_success(self) -> None:
        provider = OllamaProvider(base_url="http://127.0.0.1:11434", model="deskocrates")
        fake_resp = _FakeHTTPResponse(
            {"message": {"content": "Chiều xuống rồi, não đã chuyển sang chế độ tiết kiệm điện hoàn toàn."}}
        )
        with patch("urllib.request.urlopen", return_value=fake_resp):
            quote = provider.generate(_make_context())
        self.assertEqual(quote.source, "ollama:deskocrates")
        self.assertIn("tiết kiệm điện", quote.text)

    def test_openai_compat_generate_success_and_http_error(self) -> None:
        provider = OpenAICompatibleProvider(
            base_url="https://example.com/v1",
            model="test-model",
            api_key="sk-test",
        )
        fake_resp = _FakeHTTPResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": "Mở mười tab buổi sáng chỉ để tạo cảm giác mình đang bận rộn thật."
                        }
                    }
                ]
            }
        )
        with patch("urllib.request.urlopen", return_value=fake_resp):
            quote = provider.generate(_make_context())
        self.assertEqual(quote.source, "api:test-model")
        self.assertIn("mười tab", quote.text)

        err = urllib.error.HTTPError(
            url="https://example.com/v1/chat/completions",
            code=429,
            msg="Too Many Requests",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b""),
        )
        with patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(ProviderError) as ctx:
                provider.generate(_make_context())
        self.assertEqual(str(ctx.exception), "api_http_429")


class TestLlamaCppLifecycle(unittest.TestCase):
    def _make_script(self, directory: Path, name: str, body: str) -> Path:
        path = directory / name
        path.write_text(f"#!/usr/bin/env python3\n{body}\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def test_build_command_uses_ctx_512_without_newline_stop(self) -> None:
        provider = LlamaCppProvider()
        cmd = provider.build_command(
            binary=Path("/tmp/llama-completion"),
            model=Path("/tmp/model.gguf"),
            prompt="hello",
        )
        ctx_idx = cmd.index("-c")
        self.assertEqual(cmd[ctx_idx + 1], "512")
        n_idx = cmd.index("-n")
        self.assertEqual(cmd[n_idx + 1], "80")
        # -r "\n" breaks -cnv chat templates ending in "<start_of_turn>model\n"
        self.assertNotIn("-r", cmd)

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

                cache_file = resolve_prompt_cache_path(model.resolve(), provider.ctx_size)
                assert cache_file is not None
                cache_file.write_bytes(b"CORRUPT")

                quote = provider.generate(_make_context())
                self.assertIn("về kịp lúc", quote.text)
                self.assertFalse(cache_file.exists())


if __name__ == "__main__":
    unittest.main()
