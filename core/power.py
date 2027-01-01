"""Linux /sys/class/power_supply check to keep background AI refills battery-safe."""

from __future__ import annotations

from pathlib import Path

DEFAULT_POWER_SUPPLY_DIR = Path("/sys/class/power_supply")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def can_run_background_refill(
    min_battery_pct: int = 30,
    power_supply_dir: Path | None = None,
) -> tuple[bool, str]:
    """Return (allowed, reason) for background GGUF pool refill.

    Allowed when:
    - Desktop / no battery detected under /sys/class/power_supply
    - AC mains adapter is online or a battery is charging/full
    - min_battery_pct <= 0 (battery guard disabled)
    - Highest reported battery capacity >= min_battery_pct
    """
    root = power_supply_dir if power_supply_dir is not None else DEFAULT_POWER_SUPPLY_DIR
    if not root.is_dir():
        return True, "desktop_no_battery"

    try:
        entries = sorted(root.iterdir())
    except OSError:
        return True, "power_supply_unreadable"

    ac_online = False
    has_battery = False
    charging_or_full = False
    capacities: list[int] = []

    for entry in entries:
        if not entry.is_dir():
            continue
        supply_type = _read_text(entry / "type").lower()
        if supply_type == "mains":
            if _read_text(entry / "online") == "1":
                ac_online = True
        elif supply_type == "battery":
            has_battery = True
            status = _read_text(entry / "status").lower()
            if status in {"charging", "full", "not charging"}:
                charging_or_full = True
            cap_raw = _read_text(entry / "capacity")
            if cap_raw:
                try:
                    capacities.append(max(0, min(100, int(cap_raw))))
                except ValueError:
                    pass

    if not has_battery:
        return True, "desktop_no_battery"
    if ac_online or charging_or_full:
        return True, "ac_power"
    if min_battery_pct <= 0:
        return True, "battery_guard_disabled"
    if not capacities:
        return True, "battery_unknown"

    level = max(capacities)
    if level >= min_battery_pct:
        return True, f"battery_{level}pct"
    return False, f"low_battery_{level}pct"
