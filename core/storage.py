"""Persistent XDG storage for configuration, quote history, and arc progress."""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from core.models import AppConfig, ArcState, QuoteResult


logger = logging.getLogger(__name__)
APP_SLUG = "deskocrates"


def default_config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_SLUG / "config.json"


def default_db_path() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP_SLUG / "history.db"


class Storage:
    """Manages JSON config and SQLite history/arc state."""

    def __init__(
        self,
        db_path: Path | None = None,
        config_path: Path | None = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.config_path = (
            Path(config_path) if config_path is not None else default_config_path()
        )
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS quotes_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    time_slot TEXT NOT NULL,
                    notification_title TEXT NOT NULL,
                    arc_id TEXT,
                    arc_title TEXT,
                    beat_index INTEGER,
                    beat_total INTEGER,
                    source TEXT NOT NULL,
                    is_favorite INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_quotes_history_created_at
                    ON quotes_history(created_at);

                CREATE TABLE IF NOT EXISTS arc_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    active_arc_id TEXT,
                    active_time_slot TEXT,
                    next_beat_index INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS arc_usage (
                    arc_id TEXT PRIMARY KEY,
                    last_used_at TEXT NOT NULL,
                    use_count INTEGER NOT NULL DEFAULT 1
                );
                """
            )

    # --- Config ---

    def load_config(self) -> AppConfig:
        if not self.config_path.exists():
            return AppConfig()
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return AppConfig.from_dict(data)
            logger.warning("Invalid config root type in %s; using defaults.", self.config_path)
        except json.JSONDecodeError as exc:
            backup_path = self.config_path.with_name(f"{self.config_path.name}.corrupt.bak")
            try:
                shutil.copy2(self.config_path, backup_path)
                os.chmod(backup_path, 0o600)
                logger.warning(
                    "Corrupt JSON in %s (%s); backed up to %s and using defaults.",
                    self.config_path,
                    exc,
                    backup_path,
                )
            except OSError:
                logger.warning("Corrupt JSON in %s (%s); using defaults.", self.config_path, exc)
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("Could not read %s (%s); using defaults.", self.config_path, exc)
        return AppConfig()

    def save_config(self, config: AppConfig) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.config_path.with_suffix(".tmp")
        payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2) + "\n"
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, self.config_path)
            os.chmod(self.config_path, 0o600)
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    # --- Quote History ---

    def save_quote(self, quote: QuoteResult) -> QuoteResult:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO quotes_history (
                    text, time_slot, notification_title, arc_id, arc_title,
                    beat_index, beat_total, source, is_favorite, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    quote.text,
                    quote.time_slot,
                    quote.notification_title,
                    quote.arc_id,
                    quote.arc_title,
                    quote.beat_index,
                    quote.beat_total,
                    quote.source,
                    1 if quote.is_favorite else 0,
                    quote.created_at,
                ),
            )
            quote.record_id = int(cursor.lastrowid)
        return quote

    def get_recent_quotes(
        self,
        limit: int = 30,
        favorites_only: bool = False,
    ) -> list[QuoteResult]:
        query = (
            "SELECT * FROM quotes_history "
            + ("WHERE is_favorite = 1 " if favorites_only else "")
            + "ORDER BY id DESC LIMIT ?"
        )
        with self._connect() as conn:
            rows = conn.execute(query, (limit,)).fetchall()
        return [
            QuoteResult(
                record_id=int(row["id"]),
                text=str(row["text"]),
                time_slot=str(row["time_slot"]),
                notification_title=str(row["notification_title"]),
                arc_id=row["arc_id"],
                arc_title=row["arc_title"],
                beat_index=row["beat_index"],
                beat_total=row["beat_total"],
                source=str(row["source"]),
                is_favorite=bool(row["is_favorite"]),
                created_at=str(row["created_at"]),
            )
            for row in rows
        ]

    def toggle_favorite(self, record_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT is_favorite FROM quotes_history WHERE id = ?",
                (record_id,),
            ).fetchone()
            if row is None:
                return False
            new_val = 0 if row["is_favorite"] else 1
            conn.execute(
                "UPDATE quotes_history SET is_favorite = ? WHERE id = ?",
                (new_val, record_id),
            )
            return bool(new_val)

    def get_today_count(self, now: datetime) -> int:
        day_prefix = now.strftime("%Y-%m-%d")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM quotes_history WHERE created_at LIKE ?",
                (f"{day_prefix}%",),
            ).fetchone()
        return int(row["cnt"]) if row is not None else 0

    # --- Arc State & Cooldown ---

    def get_arc_state(self) -> ArcState:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT active_arc_id, active_time_slot, next_beat_index "
                "FROM arc_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return ArcState()
        return ArcState(
            active_arc_id=row["active_arc_id"],
            active_time_slot=row["active_time_slot"],
            next_beat_index=int(row["next_beat_index"]),
        )

    def set_arc_state(self, state: ArcState, now: datetime) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO arc_state (id, active_arc_id, active_time_slot, next_beat_index, updated_at)
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    active_arc_id = excluded.active_arc_id,
                    active_time_slot = excluded.active_time_slot,
                    next_beat_index = excluded.next_beat_index,
                    updated_at = excluded.updated_at
                """,
                (
                    state.active_arc_id,
                    state.active_time_slot,
                    state.next_beat_index,
                    now.isoformat(timespec="seconds"),
                ),
            )

    def mark_arc_used(self, arc_id: str, now: datetime) -> None:
        ts = now.isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO arc_usage (arc_id, last_used_at, use_count)
                VALUES (?, ?, 1)
                ON CONFLICT(arc_id) DO UPDATE SET
                    last_used_at = excluded.last_used_at,
                    use_count = arc_usage.use_count + 1
                """,
                (arc_id, ts),
            )

    def get_arc_usage(self) -> dict[str, tuple[str, int]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT arc_id, last_used_at, use_count FROM arc_usage"
            ).fetchall()
        return {
            str(row["arc_id"]): (str(row["last_used_at"]), int(row["use_count"]))
            for row in rows
        }
