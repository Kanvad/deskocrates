#!/usr/bin/env python3
"""Generate runtime-exact prompts for Step 3 On-policy sampling from M_sft on Colab."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.context import SLOT_TOPIC_HINTS, TIME_SLOTS, build_context
from core.providers.base import SYSTEM_PROMPT, build_user_turn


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


def _extract_slot(rec: dict[str, Any]) -> str:
    meta = rec.get("meta")
    if isinstance(meta, dict) and meta.get("time_slot") in TIME_SLOTS:
        return str(meta["time_slot"])
    return "unknown"


def _extract_assistant(rec: dict[str, Any]) -> str:
    msgs = rec.get("messages") or []
    if msgs and isinstance(msgs[-1], dict) and msgs[-1].get("role") == "assistant":
        return str(msgs[-1].get("content", "")).strip()
    return ""


def build_onpolicy_prompts(
    train_records: list[dict[str, Any]],
    val_records: list[dict[str, Any]] | None = None,
    *,
    per_slot: int = 100,
    opening_ratio: float = 0.50,
    unguided_opening_ratio: float = 0.20,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Build balanced opening (with/without topic_hint) + continuation prompts for M_sft."""
    rng = random.Random(seed)
    val_texts = {_extract_assistant(r).lower() for r in (val_records or []) if _extract_assistant(r)}
    anchor_time = datetime(2027, 1, 2, 12, 0)

    prompts: list[dict[str, Any]] = []
    seen_user_turns: set[str] = set()

    for slot in TIME_SLOTS:
        slot_rows = [
            r
            for r in train_records
            if _extract_slot(r) == slot and _extract_assistant(r).lower() not in val_texts
        ]
        # Collect rich topic hints: all runtime SLOT_TOPIC_HINTS first + extra meta.topic angles
        hint_candidates: list[str] = list(SLOT_TOPIC_HINTS[slot])
        seen_hints = {h.lower() for h in hint_candidates}
        for r in slot_rows:
            topic = str((r.get("meta") or {}).get("topic") or "").strip().rstrip(".")
            if topic and topic.lower() not in seen_hints:
                hint_candidates.append(topic)
                seen_hints.add(topic.lower())

        n_openings = round(per_slot * max(0.0, min(1.0, opening_ratio)))
        n_unguided = round(n_openings * max(0.0, min(1.0, unguided_opening_ratio)))
        n_guided = max(0, n_openings - n_unguided)
        n_continuations = max(0, per_slot - n_openings)

        # 1. Guided openings (covering every runtime SLOT_TOPIC_HINTS item first)
        guided_hints = list(SLOT_TOPIC_HINTS[slot])
        extra_hints = hint_candidates[len(SLOT_TOPIC_HINTS[slot]) :]
        rng.shuffle(extra_hints)
        guided_hints.extend(extra_hints)

        slot_prompts: list[dict[str, Any]] = []
        for idx in range(n_guided):
            hint = guided_hints[idx % len(guided_hints)]
            ctx = build_context(now=anchor_time, recent_quotes=(), time_slot=slot, topic_hint=hint)
            user_turn = build_user_turn(ctx, max_recent=1)
            pid = hashlib.sha1(f"{slot}:open:{idx}:{hint}".encode("utf-8")).hexdigest()[:16]
            slot_prompts.append(
                {
                    "prompt_id": pid,
                    "time_slot": slot,
                    "turn_kind": "opening",
                    "topic_hint": hint,
                    "anchor_quote": None,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_turn},
                    ],
                }
            )
            seen_user_turns.add(user_turn)

        # 2. Unguided openings (stress-test default open prompt without topic_hint)
        for idx in range(n_unguided):
            ctx = build_context(now=anchor_time, recent_quotes=(), time_slot=slot, topic_hint=None)
            user_turn = build_user_turn(ctx, max_recent=1)
            pid = hashlib.sha1(f"{slot}:open_free:{idx}".encode("utf-8")).hexdigest()[:16]
            slot_prompts.append(
                {
                    "prompt_id": pid,
                    "time_slot": slot,
                    "turn_kind": "opening",
                    "topic_hint": None,
                    "anchor_quote": None,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_turn},
                    ],
                }
            )

        # 3. Continuation prompts anchored on real same-slot quotes
        anchors = [_extract_assistant(r) for r in slot_rows if _extract_assistant(r)]
        unique_anchors = list(dict.fromkeys(anchors))
        rng.shuffle(unique_anchors)

        cont_added = 0
        for anchor in unique_anchors:
            if cont_added >= n_continuations:
                break
            ctx = build_context(now=anchor_time, recent_quotes=(anchor,), time_slot=slot)
            user_turn = build_user_turn(ctx, max_recent=1)
            if user_turn in seen_user_turns:
                continue
            seen_user_turns.add(user_turn)
            pid = hashlib.sha1(f"{slot}:cont:{anchor}".encode("utf-8")).hexdigest()[:16]
            slot_prompts.append(
                {
                    "prompt_id": pid,
                    "time_slot": slot,
                    "turn_kind": "continuation",
                    "topic_hint": None,
                    "anchor_quote": anchor,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_turn},
                    ],
                }
            )
            cont_added += 1

        prompts.extend(slot_prompts)

    rng.shuffle(prompts)
    return prompts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Step 3 on-policy prompt set for M_sft")
    parser.add_argument(
        "--train-input",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "train_curated.jsonl",
    )
    parser.add_argument(
        "--val-input",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "val_curated.jsonl",
    )
    parser.add_argument("--per-slot", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--out",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "onpolicy_prompts.jsonl",
    )
    args = parser.parse_args(argv)

    train_path = args.train_input
    if not train_path.is_file():
        train_path = PROJECT_ROOT / "training" / "data_generated" / "train_clean.jsonl"

    val_rows = _read_jsonl(args.val_input) if args.val_input and args.val_input.is_file() else []
    train_rows = _read_jsonl(train_path)
    prompts = build_onpolicy_prompts(
        train_rows,
        val_rows,
        per_slot=args.per_slot,
        seed=args.seed,
    )
    _write_jsonl(args.out, prompts)
    openings = sum(1 for p in prompts if p["turn_kind"] == "opening")
    guided = sum(1 for p in prompts if p["topic_hint"])
    print(
        json.dumps(
            {
                "output": str(args.out),
                "total_prompts": len(prompts),
                "openings": openings,
                "guided_openings": guided,
                "continuations": len(prompts) - openings,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
