"""Factory for instantiating the local GGUF AI provider from AppConfig."""

from __future__ import annotations

from core.models import AppConfig
from core.providers.base import QuoteProvider
from core.providers.llama_cpp import LlamaCppProvider


def create_ai_provider(config: AppConfig) -> QuoteProvider | None:
    if config.source_mode == "llama_cpp":
        return LlamaCppProvider(
            model_path=config.gguf_model_path,
            threads=config.gguf_threads,
        )
    return None
