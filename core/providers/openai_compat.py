"""OpenAI-compatible HTTP provider (works with Gemini OpenAI-compat, OpenAI, Groq, etc.)."""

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


class OpenAICompatibleProvider(QuoteProvider):
    name = "openai_compat"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model.strip()
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds

    def generate(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        del cancel_event
        if not self.api_key:
            raise ProviderError("missing_api_key")
        if not self.base_url or not self.model:
            raise ProviderError("missing_api_config")

        url = validate_http_url(f"{self.base_url}/chat/completions")
        payload = {
            "model": self.model,
            "temperature": 0.9,
            "max_tokens": 110,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_user_prompt(context, retry_hint)},
            ],
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise ProviderError(f"api_http_{exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"api_unreachable: {exc}") from exc

        try:
            data = json.loads(raw)
            choices = data.get("choices") or []
            content = str(choices[0]["message"]["content"]).strip()
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"api_bad_response: {exc}") from exc

        if not content:
            raise ProviderError("api_empty_response")

        return QuoteResult(
            text=content,
            time_slot=context.time_slot,
            notification_title=context.voice.notification_title,
            source=f"api:{self.model}",
            created_at=context.timestamp.isoformat(timespec="seconds"),
            arc_title=f"AI nối mạch ({context.voice.label})",
        )
