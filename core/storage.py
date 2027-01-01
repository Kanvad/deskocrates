"""Persistent XDG storage for configuration, quote history, and arc progress."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

from core.config_store import load_config_file, save_config_file
from core.context import TIME_SLOTS
from core.models import AppConfig, ArcState, QuoteResult
from core.schema import SCHEMA_SQL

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
            conn.executescript(SCHEMA_SQL)

    # --- Config ---

    def load_config(self) -> AppConfig:
        return load_config_file(self.config_path)

    def save_config(self, config: AppConfig) -> None:
        save_config_file(self.config_path, config)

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
            if cursor.lastrowid is None:
                raise RuntimeError("INSERT không trả về lastrowid")
            quote.record_id = cursor.lastrowid
        return quote

    def get_recent_quotes(
        self,
        limit: int = 30,
        favorites_only: bool = False,
        search_query: str = "",
        time_slot: str | None = None,
    ) -> list[QuoteResult]:
        clauses: list[str] = []
        params: list[object] = []

        if favorites_only:
            clauses.append("is_favorite = 1")
        if time_slot:
            clauses.append("time_slot = ?")
            params.append(time_slot)
        cleaned_query = search_query.strip()
        if cleaned_query:
            escaped = (
                cleaned_query.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            clauses.append(
                "(text LIKE ? ESCAPE '\\' OR COALESCE(arc_title, '') LIKE ? ESCAPE '\\')"
            )
            params.extend((pattern, pattern))

        where_sql = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        query = f"SELECT * FROM quotes_history {where_sql}ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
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

    def get_favorites_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM quotes_history WHERE is_favorite = 1"
            ).fetchone()
        return int(row["cnt"]) if row is not None else 0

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

    # --- Rolling Quote Pool ---

    def add_pool_quote(self, quote: QuoteResult, model_fingerprint: str) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO quote_pool (
                    time_slot, text, notification_title, source,
                    model_fingerprint, arc_title, created_at, consumed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    quote.time_slot,
                    quote.text,
                    quote.notification_title,
                    quote.source,
                    model_fingerprint,
                    quote.arc_title,
                    quote.created_at,
                ),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("INSERT không trả về lastrowid")
            return cursor.lastrowid

    def pop_pool_quote(
        self,
        time_slot: str,
        model_fingerprint: str,
        now: datetime,
        max_age_days: int = 7,
    ) -> QuoteResult | None:
        cutoff = (now - timedelta(days=max_age_days)).isoformat(timespec="seconds")
        consumed_ts = now.isoformat(timespec="seconds")
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, time_slot, text, notification_title, source, arc_title
                FROM quote_pool
                WHERE time_slot = ?
                  AND model_fingerprint = ?
                  AND consumed_at IS NULL
                  AND created_at >= ?
                ORDER BY id ASC
                LIMIT 1
                """,
                (time_slot, model_fingerprint, cutoff),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE quote_pool SET consumed_at = ? WHERE id = ?",
                (consumed_ts, int(row["id"])),
            )
        return QuoteResult(
            text=str(row["text"]),
            time_slot=str(row["time_slot"]),
            notification_title=str(row["notification_title"]),
            source=str(row["source"]),
            created_at=consumed_ts,
            arc_title=row["arc_title"],
        )

    def get_pool_counts(
        self,
        model_fingerprint: str | None = None,
        now: datetime | None = None,
        max_age_days: int = 7,
    ) -> dict[str, int]:
        counts = {slot: 0 for slot in TIME_SLOTS}
        clauses = ["consumed_at IS NULL"]
        params: list[object] = []
        if model_fingerprint is not None:
            clauses.append("model_fingerprint = ?")
            params.append(model_fingerprint)
        if now is not None:
            cutoff = (now - timedelta(days=max_age_days)).isoformat(timespec="seconds")
            clauses.append("created_at >= ?")
            params.append(cutoff)
        query = (
            "SELECT time_slot, COUNT(*) AS cnt FROM quote_pool WHERE "
            + " AND ".join(clauses)
            + " GROUP BY time_slot"
        )
        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        for row in rows:
            slot = str(row["time_slot"])
            if slot in counts:
                counts[slot] = int(row["cnt"])
        return counts

    def get_pool_texts(
        self,
        time_slot: str | None = None,
        model_fingerprint: str | None = None,
        limit: int = 50,
    ) -> list[str]:
        clauses = ["consumed_at IS NULL"]
        params: list[object] = []
        if time_slot is not None:
            clauses.append("time_slot = ?")
            params.append(time_slot)
        if model_fingerprint is not None:
            clauses.append("model_fingerprint = ?")
            params.append(model_fingerprint)
        params.append(max(1, int(limit)))
        query = (
            "SELECT text FROM quote_pool WHERE "
            + " AND ".join(clauses)
            + " ORDER BY id DESC LIMIT ?"
        )
        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [str(row["text"]) for row in rows]

    def prune_pool(
        self,
        active_fingerprint: str | None,
        now: datetime,
        max_age_days: int = 7,
    ) -> int:
        cutoff = (now - timedelta(days=max_age_days)).isoformat(timespec="seconds")
        with self._connect() as conn:
            if active_fingerprint is not None:
                cursor = conn.execute(
                    """
                    DELETE FROM quote_pool
                    WHERE consumed_at IS NOT NULL
                       OR created_at < ?
                       OR model_fingerprint != ?
                    """,
                    (cutoff, active_fingerprint),
                )
            else:
                cursor = conn.execute(
                    """
                    DELETE FROM quote_pool
                    WHERE consumed_at IS NOT NULL
                       OR created_at < ?
                    """,
                    (cutoff,),
                )
            return int(cursor.rowcount)

    def clear_pool(self, time_slot: str | None = None) -> int:
        with self._connect() as conn:
            if time_slot is not None:
                cursor = conn.execute(
                    "DELETE FROM quote_pool WHERE time_slot = ?",
                    (time_slot,),
                )
            else:
                cursor = conn.execute("DELETE FROM quote_pool")
            return int(cursor.rowcount)
