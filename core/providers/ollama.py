"""Local Ollama provider with short keep_alive so RAM is freed right after generation."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

from core.models import ContextSnapshot, QuoteResult
from core.providers.base import (
    SYSTEM_PROMPT,
    ProviderError,
    QuoteProvider,
    build_user_prompt,
    validate_http_url,
)


class OllamaProvider(QuoteProvider):
    name = "ollama"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "deskocrates",
        keep_alive: str = "10s",
        timeout_seconds: float = 25.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model.strip() or "deskocrates"
        self.keep_alive = keep_alive.strip() or "10s"
        self.timeout_seconds = timeout_seconds

    def build_payload(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
    ) -> dict[str, object]:
        return {
            "model": self.model,
            "stream": False,
            "keep_alive": self.keep_alive,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_user_prompt(context, retry_hint)},
            ],
            "options": {
                "temperature": 0.85,
                "top_p": 0.9,
                "repeat_penalty": 1.15,
                "num_ctx": 512,
                "num_predict": 72,
                "stop": ["\n"],
            },
        }

    def generate(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        del cancel_event
        url = validate_http_url(f"{self.base_url}/api/chat")
        payload = self.build_payload(context, retry_hint=retry_hint)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"ollama_unreachable: {exc}") from exc

        try:
            data = json.loads(raw)
            content = str(data.get("message", {}).get("content", "")).strip()
        except (json.JSONDecodeError, AttributeError, TypeError) as exc:
            raise ProviderError(f"ollama_bad_response: {exc}") from exc

        if not content:
            raise ProviderError("ollama_empty_response")

        return QuoteResult(
            text=content,
            time_slot=context.time_slot,
            notification_title=context.voice.notification_title,
            source=f"ollama:{self.model}",
            created_at=context.timestamp.isoformat(timespec="seconds"),
            arc_title=f"AI nối mạch ({context.voice.label})",
        )
