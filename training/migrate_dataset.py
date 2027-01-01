#!/usr/bin/env python3
"""Migrate legacy 5-slot stateful JSONL datasets to clean 4-slot stateless format."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.context import TIME_SLOTS
from core.providers.base import SYSTEM_PROMPT
from core.quality_gate import QualityGate, find_fixed_time_reasons
from training.prepare_dataset import _format_user_turn
from training.validate_dataset import validate_records

# Opening connectors that strongly depend on a preceding sentence.
_ANAPHORIC_START_RE = re.compile(
    r"^(?:"
    r"bởi\s+(?:vậy|thế)|vì\s+(?:vậy|thế)|thế\s+(?:nên|nhưng|là)|cho\s+nên|do\s+đó|từ\s+đó|"
    r"nhưng\b|tuy\s+nhiên|ngược\s+lại|nhờ\s+(?:vậy|thế)|thậm\s+chí|hơn\s+nữa|ngoài\s+ra|"
    r"đó\s+là|điều\s+(?:đó|ấy)|cảm\s+giác\s+(?:đó|ấy|này)|khoảnh\s+khắc\s+(?:đó|ấy)|"
    r"thói\s+quen\s+(?:đó|ấy)|sự\s+\w+\s+(?:đó|ấy)|chính\s+(?:vì|nhờ|bởi|nó)|"
    r"nó\s+|kết\s+quả\s+(?:là|ấy)|cuối\s+cùng\s+thì"
    r")",
    flags=re.IGNORECASE,
)


def _extract_prior_quotes(user_text: str) -> list[str]:
    """Extract prior quote bullet lines from a legacy user prompt."""
    priors: list[str] = []
    in_section = False
    for line in user_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Các câu gần nhất"):
            in_section = True
            continue
        if in_section:
            if stripped.startswith("- "):
                item = stripped[2:].strip()
                if item:
                    priors.append(item)
            else:
                in_section = False
    return priors


def _is_self_contained(text: str) -> bool:
    """Return True if a quote can stand alone cleanly as an opening turn."""
    stripped = text.strip()
    if _ANAPHORIC_START_RE.search(stripped):
        return False
    return " ấy " not in f" {stripped.lower()} " and " đó," not in stripped.lower()


def _normalize_user_and_turn(
    slot: str,
    turn_kind: str,
    arc_id: str,
    user_text: str,
    assistant_text: str,
    keep_transitions: bool = False,
) -> tuple[str, str] | None:
    """Rebuild stateless user turn (max_recent=1) or return None if incoherent."""
    priors = _extract_prior_quotes(user_text)
    last_prior = priors[-1] if priors else None

    if turn_kind == "transition":
        from_late_night = arc_id.startswith("late_night__to__")
        if (
            not keep_transitions
            or from_late_night
            or not last_prior
            or bool(find_fixed_time_reasons(last_prior))
        ):
            if not _is_self_contained(assistant_text):
                return None
            return _format_user_turn(slot, [], "opening"), "opening"
        return _format_user_turn(slot, [last_prior], "transition"), "transition"

    if turn_kind == "continuation":
        if not last_prior or bool(find_fixed_time_reasons(last_prior)):
            if not _is_self_contained(assistant_text):
                return None
            return _format_user_turn(slot, [], "opening"), "opening"
        return _format_user_turn(slot, [last_prior], "continuation"), "continuation"

    return _format_user_turn(slot, [], "opening"), "opening"


def migrate_sft_records(
    records: list[dict[str, Any]],
    keep_transitions: bool = False,
    similarity_threshold: float = 0.55,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Filter and rebuild legacy SFT ChatML records into clean 4-slot stateless records."""
    gate = QualityGate(max_similarity=similarity_threshold, reject_fixed_time=True)
    stats: Counter[str] = Counter()
    migrated: list[dict[str, Any]] = []

    for rec in records:
        stats["input"] += 1
        meta = dict(rec.get("meta") or {})
        slot = str(meta.get("time_slot", "")).strip()
        if slot not in TIME_SLOTS:
            stats["dropped_invalid_slot"] += 1
            continue

        messages = rec.get("messages") or []
        if len(messages) < 2 or messages[-1].get("role") != "assistant":
            stats["dropped_schema"] += 1
            continue

        user_text = ""
        for msg in messages:
            if isinstance(msg, dict) and msg.get("role") == "user":
                user_text = str(msg.get("content", ""))
                break
        assistant_text = str(messages[-1].get("content", "")).strip()

        verdict = gate.check(assistant_text, recent_quotes=())
        if not verdict.passed:
            if any(
                r.startswith(("fixed_weekday:", "fixed_clock_time:")) for r in verdict.reasons
            ):
                stats["dropped_fixed_time"] += 1
            else:
                stats["dropped_quality"] += 1
            continue

        turn_kind = str(meta.get("turn_kind", "opening")).strip()
        arc_id = str(meta.get("arc_id", "")).strip()
        rebuilt = _normalize_user_and_turn(
            slot=slot,
            turn_kind=turn_kind,
            arc_id=arc_id,
            user_text=user_text,
            assistant_text=verdict.cleaned_text,
            keep_transitions=keep_transitions,
        )
        if rebuilt is None:
            stats["dropped_dangling_context"] += 1
            continue

        new_user_text, new_turn_kind = rebuilt
        meta["turn_kind"] = new_turn_kind
        migrated.append(
            {
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": new_user_text},
                    {"role": "assistant", "content": verdict.cleaned_text},
                ],
                "meta": meta,
            }
        )

    report = validate_records(
        migrated,
        similarity_threshold=similarity_threshold,
        reject_fixed_time=True,
        reject_stale_prompt=True,
    )
    stats["dropped_duplicate"] = report.rejected_duplicate
    stats["output"] = report.valid_rows
    return report.cleaned_records, dict(stats)


def migrate_dpo_records(
    records: list[dict[str, Any]],
    keep_transitions: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Filter and rebuild legacy DPO pairs into clean 4-slot stateless format."""
    gate = QualityGate(reject_fixed_time=True)
    stats: Counter[str] = Counter()
    migrated: list[dict[str, Any]] = []
    seen_chosen: set[str] = set()

    for rec in records:
        stats["input"] += 1
        meta = dict(rec.get("meta") or {})
        slot = str(meta.get("time_slot", "")).strip()
        if slot not in TIME_SLOTS:
            stats["dropped_invalid_slot"] += 1
            continue

        prompt_msgs = rec.get("prompt") or []
        chosen_msgs = rec.get("chosen") or []
        rejected_msgs = rec.get("rejected") or []
        if not prompt_msgs or not chosen_msgs or not rejected_msgs:
            stats["dropped_schema"] += 1
            continue

        user_text = ""
        for msg in prompt_msgs:
            if isinstance(msg, dict) and msg.get("role") == "user":
                user_text = str(msg.get("content", ""))
                break

        chosen_text = str(chosen_msgs[-1].get("content", "")).strip()
        rejected_text = str(rejected_msgs[-1].get("content", "")).strip()
        if not chosen_text or not rejected_text:
            stats["dropped_schema"] += 1
            continue

        verdict = gate.check(chosen_text, recent_quotes=())
        if not verdict.passed:
            if any(
                r.startswith(("fixed_weekday:", "fixed_clock_time:")) for r in verdict.reasons
            ):
                stats["dropped_fixed_time"] += 1
            else:
                stats["dropped_quality"] += 1
            continue

        lowered = verdict.cleaned_text.lower()
        if lowered in seen_chosen:
            stats["dropped_duplicate"] += 1
            continue

        turn_kind = str(meta.get("turn_kind", "opening")).strip()
        arc_id = str(meta.get("arc_id", "")).strip()
        rebuilt = _normalize_user_and_turn(
            slot=slot,
            turn_kind=turn_kind,
            arc_id=arc_id,
            user_text=user_text,
            assistant_text=verdict.cleaned_text,
            keep_transitions=keep_transitions,
        )
        if rebuilt is None:
            stats["dropped_dangling_context"] += 1
            continue

        new_user_text, new_turn_kind = rebuilt
        meta["turn_kind"] = new_turn_kind
        seen_chosen.add(lowered)
        migrated.append(
            {
                "prompt": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": new_user_text},
                ],
                "chosen": [{"role": "assistant", "content": verdict.cleaned_text}],
                "rejected": [{"role": "assistant", "content": rejected_text}],
                "meta": meta,
            }
        )

    stats["output"] = len(migrated)
    return migrated, dict(stats)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Chuẩn hóa bộ dữ liệu cũ sang 4 khung giờ Stateless và lọc bỏ mốc giờ/thứ cố định."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated",
    )
    parser.add_argument("--keep-transitions", action="store_true")
    parser.add_argument("--backup", action="store_true")
    args = parser.parse_args(argv)

    data_dir: Path = args.data_dir
    if args.backup:
        backup_dir = data_dir / "legacy_backup"
        backup_dir.mkdir(parents=True, exist_ok=True)
        for name in ("train_clean.jsonl", "val.jsonl", "dpo.jsonl"):
            src = data_dir / name
            dst = backup_dir / name
            if src.exists() and not dst.exists():
                shutil.copy2(src, dst)
        print(f"Đã sao lưu dữ liệu cũ vào: {backup_dir}")

    for src_name, out_name in (
        ("train_clean.jsonl", "train_migrated.jsonl"),
        ("val.jsonl", "val_migrated.jsonl"),
    ):
        src_path = data_dir / src_name
        if not src_path.exists():
            continue
        rows = _read_jsonl(src_path)
        cleaned, stats = migrate_sft_records(rows, keep_transitions=args.keep_transitions)
        _write_jsonl(data_dir / out_name, cleaned)
        slot_counts = Counter(r["meta"]["time_slot"] for r in cleaned)
        turn_counts = Counter(r["meta"]["turn_kind"] for r in cleaned)
        print(f"=== {src_name} -> {out_name} ===")
        print(f"  Stats: {stats}")
        print(f"  Slots: {dict(slot_counts)}")
        print(f"  Turns: {dict(turn_counts)}")

    dpo_src = data_dir / "dpo.jsonl"
    if dpo_src.exists():
        dpo_rows = _read_jsonl(dpo_src)
        dpo_clean, dpo_stats = migrate_dpo_records(
            dpo_rows, keep_transitions=args.keep_transitions
        )
        _write_jsonl(data_dir / "dpo_migrated.jsonl", dpo_clean)
        slot_counts = Counter(r["meta"]["time_slot"] for r in dpo_clean)
        print("=== dpo.jsonl -> dpo_migrated.jsonl ===")
        print(f"  Stats: {dpo_stats}")
        print(f"  Slots: {dict(slot_counts)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
