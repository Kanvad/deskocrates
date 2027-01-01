"""Factory for instantiating optional AI providers from AppConfig."""

from __future__ import annotations

import os

from core.models import AppConfig
from core.providers.base import QuoteProvider
from core.providers.llama_cpp import LlamaCppProvider
from core.providers.ollama import OllamaProvider
from core.providers.openai_compat import OpenAICompatibleProvider


def create_ai_provider(config: AppConfig) -> QuoteProvider | None:
    if config.source_mode == "llama_cpp":
        return LlamaCppProvider(
            model_path=config.gguf_model_path,
            threads=config.gguf_threads,
        )
    if config.source_mode == "ollama":
        return OllamaProvider(
            base_url=config.ollama_url,
            model=config.ollama_model,
            keep_alive=config.ollama_keep_alive,
        )
    if config.source_mode == "openai_compat":
        api_key = os.environ.get("DESKOCRATES_API_KEY", "").strip() or config.api_key
        return OpenAICompatibleProvider(
            base_url=config.api_base_url,
            model=config.api_model,
            api_key=api_key,
        )
    return None
