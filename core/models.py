"""Data models for context, arcs, quotes, and application configuration."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class VoiceProfile:
    slot: str
    label: str
    notification_title: str
    tone_summary: str
    style_instructions: str


@dataclass(frozen=True)
class Arc:
    id: str
    time_slot: str
    title: str
    topic: str
    tone: str
    beats: tuple[str, ...]


@dataclass(frozen=True)
class ArcState:
    active_arc_id: str | None = None
    active_time_slot: str | None = None
    next_beat_index: int = 0


@dataclass(frozen=True)
class ContextSnapshot:
    timestamp: datetime
    time_slot: str
    voice: VoiceProfile
    day_of_week_vi: str
    is_weekend: bool
    session_minutes: int
    today_count: int
    recent_quotes: tuple[str, ...] = field(default_factory=tuple)
    active_arc_id: str | None = None
    active_arc_title: str | None = None
    active_step_index: int = 0


@dataclass
class QuoteResult:
    text: str
    time_slot: str
    notification_title: str
    source: str
    created_at: str
    arc_id: str | None = None
    arc_title: str | None = None
    beat_index: int | None = None
    beat_total: int | None = None
    record_id: int | None = None
    is_favorite: bool = False
    fallback_reason: str | None = None


@dataclass
class AppConfig:
    interval_minutes: int = 30
    enabled: bool = True
    source_mode: str = "offline"  # "offline" | "llama_cpp" | "ollama" | "openai_compat"
    quiet_hours_enabled: bool = False
    quiet_start: str = "23:00"
    quiet_end: str = "07:00"
    notify_timeout_ms: int = 9000
    notify_urgency: str = "normal"  # "low" | "normal"
    gguf_model_path: str = ""
    gguf_threads: int = 0
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "deskocrates"
    ollama_keep_alive: str = "10s"
    api_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    api_model: str = "gemini-2.5-flash-lite"
    api_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AppConfig":
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        cfg = cls(**filtered)
        cfg.interval_minutes = max(1, min(360, int(cfg.interval_minutes)))
        cfg.notify_timeout_ms = max(2000, min(30000, int(cfg.notify_timeout_ms)))
        cfg.gguf_threads = max(0, min(64, int(cfg.gguf_threads)))
        if cfg.source_mode not in {"offline", "llama_cpp", "ollama", "openai_compat"}:
            cfg.source_mode = "offline"
        if cfg.notify_urgency not in {"low", "normal"}:
            cfg.notify_urgency = "normal"
        return cfg
