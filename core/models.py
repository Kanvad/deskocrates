"""Data models for context, arcs, quotes, and application configuration."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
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
    recent_quotes: tuple[str, ...] = field(default_factory=tuple)
    topic_hint: str | None = None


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
    source_mode: str = "llama_cpp"  # "llama_cpp" (default) | "offline"
    quiet_hours_enabled: bool = False
    quiet_start: str = "23:00"
    quiet_end: str = "07:00"
    notify_timeout_ms: int = 9000
    notify_urgency: str = "normal"  # "low" | "normal"
    gguf_model_path: str = ""
    gguf_threads: int = 0
    pool_target_per_slot: int = 5
    pool_low_watermark: int = 2
    pool_min_battery_pct: int = 30

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AppConfig":
        defaults = cls()
        data = raw if isinstance(raw, dict) else {}

        def _parse_int(key: str, fallback: int, low: int, high: int) -> int:
            val = data.get(key, fallback)
            if isinstance(val, bool):
                return fallback
            try:
                return max(low, min(high, int(val)))
            except (TypeError, ValueError):
                return fallback

        def _parse_bool(key: str, fallback: bool) -> bool:
            val = data.get(key, fallback)
            if isinstance(val, bool):
                return val
            if isinstance(val, str):
                lowered = val.strip().lower()
                if lowered in {"true", "1", "yes"}:
                    return True
                if lowered in {"false", "0", "no"}:
                    return False
            return fallback

        def _parse_str(key: str, fallback: str) -> str:
            val = data.get(key, fallback)
            return val if isinstance(val, str) else fallback

        source_mode = _parse_str("source_mode", defaults.source_mode)
        if source_mode not in {"offline", "llama_cpp"}:
            source_mode = defaults.source_mode

        notify_urgency = _parse_str("notify_urgency", defaults.notify_urgency)
        if notify_urgency not in {"low", "normal"}:
            notify_urgency = "normal"

        pool_target = _parse_int(
            "pool_target_per_slot",
            defaults.pool_target_per_slot,
            2,
            15,
        )
        pool_low = _parse_int(
            "pool_low_watermark",
            defaults.pool_low_watermark,
            1,
            pool_target,
        )

        return cls(
            interval_minutes=_parse_int("interval_minutes", defaults.interval_minutes, 1, 360),
            enabled=_parse_bool("enabled", defaults.enabled),
            source_mode=source_mode,
            quiet_hours_enabled=_parse_bool("quiet_hours_enabled", defaults.quiet_hours_enabled),
            quiet_start=_parse_str("quiet_start", defaults.quiet_start),
            quiet_end=_parse_str("quiet_end", defaults.quiet_end),
            notify_timeout_ms=_parse_int("notify_timeout_ms", defaults.notify_timeout_ms, 2000, 30000),
            notify_urgency=notify_urgency,
            gguf_model_path=_parse_str("gguf_model_path", defaults.gguf_model_path),
            gguf_threads=_parse_int("gguf_threads", defaults.gguf_threads, 0, 64),
            pool_target_per_slot=pool_target,
            pool_low_watermark=pool_low,
            pool_min_battery_pct=_parse_int(
                "pool_min_battery_pct",
                defaults.pool_min_battery_pct,
                0,
                80,
            ),
        )
