"""Unit tests for Storage permissions, corrupt JSON backup, AppConfig parsing, and WAL."""

from __future__ import annotations

import stat
import tempfile
import unittest
from pathlib import Path

from core.models import AppConfig
from core.storage import Storage


class TestStorageSecurity(unittest.TestCase):
    def test_save_config_sets_0600_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            storage = Storage(db_path=Path(tmp) / "history.db", config_path=cfg_path)
            storage.save_config(AppConfig(source_mode="llama_cpp"))
            mode = stat.S_IMODE(cfg_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_load_corrupt_config_creates_backup_and_returns_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text("{broken json!!!", encoding="utf-8")
            storage = Storage(db_path=Path(tmp) / "history.db", config_path=cfg_path)
            cfg = storage.load_config()
            self.assertEqual(cfg.interval_minutes, 30)
            self.assertEqual(cfg.source_mode, "llama_cpp")
            backup = cfg_path.with_name("config.json.corrupt.bak")
            self.assertTrue(backup.is_file())
            self.assertEqual(backup.read_text(encoding="utf-8"), "{broken json!!!")
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)

    def test_from_dict_isolates_invalid_field_types_and_legacy_modes(self) -> None:
        cfg = AppConfig.from_dict(
            {
                "interval_minutes": "not-an-int",
                "source_mode": "llama_cpp",
                "enabled": "false",
                "notify_urgency": "critical",
                "gguf_threads": True,
                "pool_target_per_slot": 99,
                "pool_min_battery_pct": -5,
            }
        )
        # Valid fields preserved despite unrelated bad fields
        self.assertEqual(cfg.source_mode, "llama_cpp")
        self.assertFalse(cfg.enabled)
        # Bad fields gracefully fall back to defaults or clamp to bounds
        self.assertEqual(cfg.interval_minutes, 30)
        self.assertEqual(cfg.notify_urgency, "normal")
        self.assertEqual(cfg.gguf_threads, 0)
        self.assertEqual(cfg.pool_target_per_slot, 15)
        self.assertEqual(cfg.pool_min_battery_pct, 0)

        # Legacy removed source modes fall back safely to the default (GGUF)
        for legacy in ("ollama", "openai_compat"):
            legacy_cfg = AppConfig.from_dict({"source_mode": legacy})
            self.assertEqual(legacy_cfg.source_mode, "llama_cpp")

    def test_sqlite_uses_wal_mode_and_created_at_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Storage(
                db_path=Path(tmp) / "history.db",
                config_path=Path(tmp) / "config.json",
            )
            with storage._connect() as conn:
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                self.assertEqual(str(mode).lower(), "wal")
                indexes = [
                    str(row[1])
                    for row in conn.execute("PRAGMA index_list(quotes_history)").fetchall()
                ]
                self.assertIn("idx_quotes_history_created_at", indexes)


if __name__ == "__main__":
    unittest.main()
