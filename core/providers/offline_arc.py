"""Offline provider backed by the multi-beat ArcEngine."""

from __future__ import annotations

import threading

from core.arc_engine import ArcEngine
from core.models import ContextSnapshot, QuoteResult
from core.providers.base import QuoteProvider


class OfflineArcProvider(QuoteProvider):
    name = "offline_arc"

    def __init__(self, arc_engine: ArcEngine) -> None:
        self.arc_engine = arc_engine

    def generate(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        del retry_hint, cancel_event
        return self.arc_engine.next_quote(context.time_slot, context.timestamp)
