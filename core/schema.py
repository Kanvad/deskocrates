"""SQLite schema for the Deskocrates history database."""

from __future__ import annotations

SCHEMA_SQL = """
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

CREATE TABLE IF NOT EXISTS quote_pool (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time_slot TEXT NOT NULL,
    text TEXT NOT NULL,
    notification_title TEXT NOT NULL,
    source TEXT NOT NULL,
    model_fingerprint TEXT NOT NULL,
    arc_title TEXT,
    created_at TEXT NOT NULL,
    consumed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_quote_pool_slot_consumed
    ON quote_pool(time_slot, consumed_at, id);
"""
