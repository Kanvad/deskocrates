"""Arc State Machine: advances coherent multi-beat philosophical arcs by time slot."""

from __future__ import annotations

import json
import random
from datetime import datetime
from pathlib import Path

from core.context import VOICE_PROFILES
from core.models import Arc, ArcState, QuoteResult
from core.storage import Storage


DEFAULT_ARCS_PATH = Path(__file__).resolve().parent.parent / "data" / "arcs_vi.json"


def load_arcs(path: Path | None = None) -> list[Arc]:
    src = Path(path) if path is not None else DEFAULT_ARCS_PATH
    raw = json.loads(src.read_text(encoding="utf-8"))
    arcs: list[Arc] = []
    for item in raw:
        beats = tuple(str(b).strip() for b in item["beats"] if str(b).strip())
        if not beats:
            continue
        arcs.append(
            Arc(
                id=str(item["id"]),
                time_slot=str(item["time_slot"]),
                title=str(item["title"]),
                topic=str(item["topic"]),
                tone=str(item["tone"]),
                beats=beats,
            )
        )
    return arcs


class ArcEngine:
    """Selects coherent multi-step arcs matching the current time-of-day voice."""

    def __init__(
        self,
        storage: Storage,
        arcs_path: Path | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.storage = storage
        self.arcs = load_arcs(arcs_path)
        self.arcs_by_id: dict[str, Arc] = {arc.id: arc for arc in self.arcs}
        self.arcs_by_slot: dict[str, list[Arc]] = {}
        for arc in self.arcs:
            self.arcs_by_slot.setdefault(arc.time_slot, []).append(arc)
        self._rng = rng or random.Random()

    def get_arc(self, arc_id: str | None) -> Arc | None:
        if not arc_id:
            return None
        return self.arcs_by_id.get(arc_id)

    def _choose_next_arc(self, time_slot: str, exclude_id: str | None = None) -> Arc:
        candidates = self.arcs_by_slot.get(time_slot) or self.arcs
        if not candidates:
            raise ValueError("No arcs available in dataset.")

        pool = [a for a in candidates if a.id != exclude_id] or list(candidates)
        usage = self.storage.get_arc_usage()

        # Sort by (never_used_first -> oldest_last_used -> fewest_uses)
        def sort_key(arc: Arc) -> tuple[int, str, int]:
            info = usage.get(arc.id)
            if info is None:
                return (0, "", 0)
            last_used_at, use_count = info
            return (1, last_used_at, use_count)

        pool.sort(key=sort_key)
        # Pick randomly among the freshest candidates to keep variety natural
        unused = [a for a in pool if a.id not in usage]
        if unused:
            return self._rng.choice(unused)
        top_k = pool[: min(2, len(pool))]
        return self._rng.choice(top_k)

    def next_quote(self, time_slot: str, now: datetime) -> QuoteResult:
        state = self.storage.get_arc_state()
        arc: Arc | None = None
        beat_index = 0

        if (
            state.active_arc_id
            and state.active_time_slot == time_slot
            and state.active_arc_id in self.arcs_by_id
        ):
            candidate = self.arcs_by_id[state.active_arc_id]
            if 0 <= state.next_beat_index < len(candidate.beats):
                arc = candidate
                beat_index = state.next_beat_index

        if arc is None:
            arc = self._choose_next_arc(time_slot, exclude_id=state.active_arc_id)
            beat_index = 0
            self.storage.mark_arc_used(arc.id, now)

        text = arc.beats[beat_index]
        next_index = beat_index + 1

        if next_index >= len(arc.beats):
            # Mark arc finished while preserving active_arc_id so next choice excludes it
            self.storage.set_arc_state(
                ArcState(
                    active_arc_id=arc.id,
                    active_time_slot=time_slot,
                    next_beat_index=len(arc.beats),
                ),
                now,
            )
        else:
            self.storage.set_arc_state(
                ArcState(
                    active_arc_id=arc.id,
                    active_time_slot=time_slot,
                    next_beat_index=next_index,
                ),
                now,
            )

        voice = VOICE_PROFILES[time_slot]
        return QuoteResult(
            text=text,
            time_slot=time_slot,
            notification_title=voice.notification_title,
            source="offline_arc",
            created_at=now.isoformat(timespec="seconds"),
            arc_id=arc.id,
            arc_title=arc.title,
            beat_index=beat_index + 1,
            beat_total=len(arc.beats),
        )
