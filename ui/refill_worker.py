"""Background Rolling Pool refill worker and time-slot helpers for the main window."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QWidget

from core.models import AppConfig
from core.orchestrator import QuoteOrchestrator

logger = logging.getLogger(__name__)


def compute_next_slot_boundary(now: datetime) -> datetime:
    """Return the exact datetime when the current time slot ends."""
    hour = now.hour
    if hour < 5:
        return now.replace(hour=5, minute=0, second=0, microsecond=0)
    if hour < 11:
        return now.replace(hour=11, minute=0, second=0, microsecond=0)
    if hour < 14:
        return now.replace(hour=14, minute=0, second=0, microsecond=0)
    if hour < 18:
        return now.replace(hour=18, minute=0, second=0, microsecond=0)
    return (now + timedelta(days=1)).replace(hour=5, minute=0, second=0, microsecond=0)


class PoolRefillWorker(QThread):
    """Background worker that tops up the SQLite Rolling Pool without blocking the UI."""

    finished_refill = pyqtSignal(int, str, int, bool)

    def __init__(
        self,
        orchestrator: QuoteOrchestrator,
        config: AppConfig,
        config_generation: int,
        slot: str | None = None,
        refill_all: bool = False,
        manual: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._orchestrator = orchestrator
        self._config = AppConfig.from_dict(config.to_dict())
        self.config_generation = config_generation
        self._slot = slot
        self._refill_all = refill_all
        self._manual = manual
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        total_added = 0
        error_msg = ""
        try:
            if self._refill_all:
                while not self._cancel_event.is_set():
                    now = datetime.now()
                    next_slot = self._orchestrator.select_slot_to_refill(
                        config=self._config,
                        now=now,
                        force_full=True,
                    )
                    if next_slot is None:
                        break
                    added, err = self._orchestrator.refill_pool_slot(
                        config=self._config,
                        time_slot=next_slot,
                        now=now,
                        cancel_event=self._cancel_event,
                    )
                    total_added += added
                    if err:
                        error_msg = err
                        break
            else:
                added, err = self._orchestrator.refill_pool_slot(
                    config=self._config,
                    time_slot=self._slot,
                    now=datetime.now(),
                    cancel_event=self._cancel_event,
                )
                total_added = added
                error_msg = err or ""
        except Exception as exc:  # noqa: BLE001 - thread boundary: report via signal
            logger.exception("Pool refill worker crashed")
            error_msg = str(exc)

        if not self._cancel_event.is_set():
            self.finished_refill.emit(
                total_added,
                error_msg,
                self.config_generation,
                self._manual,
            )
