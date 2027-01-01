"""Config file persistence: safe JSON load and atomic, owner-only save."""

from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

from core.models import AppConfig

logger = logging.getLogger(__name__)


def load_config_file(config_path: Path) -> AppConfig:
    """Load config JSON, backing up corrupt files and falling back to defaults."""
    if not config_path.exists():
        return AppConfig()
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return AppConfig.from_dict(data)
        logger.warning("Invalid config root type in %s; using defaults.", config_path)
    except json.JSONDecodeError as exc:
        backup_path = config_path.with_name(f"{config_path.name}.corrupt.bak")
        try:
            shutil.copy2(config_path, backup_path)
            os.chmod(backup_path, 0o600)
            logger.warning(
                "Corrupt JSON in %s (%s); backed up to %s and using defaults.",
                config_path,
                exc,
                backup_path,
            )
        except OSError:
            logger.warning("Corrupt JSON in %s (%s); using defaults.", config_path, exc)
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("Could not read %s (%s); using defaults.", config_path, exc)
    return AppConfig()

def save_config_file(config_path: Path, config: AppConfig) -> None:
    """Atomically write config JSON with owner-only permissions."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_suffix(".tmp")
    payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2) + "\n"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, config_path)
        os.chmod(config_path, 0o600)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
