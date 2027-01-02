#!/usr/bin/env python3
"""Assemble validated On-policy DPO pairs from Colab Pro judge outputs + safety anchors."""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.context import TIME_SLOTS
from core.providers.base import SYSTEM_PROMPT
from core.quality_gate import QualityGate, clean_quote_text, text_similarity

_SAFETY_REJECTION_TYPES = {
    "fixed_time_leak",
    "motivational_cliche",
    "wrong_slot_tone",
    "format_violation",
}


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


def _extract_slot(row: dict[str, Any]) -> str:
    slot = str(row.get("time_slot") or (row.get("meta") or {}).get("time_slot") or "").strip()
    if slot in TIME_SLOTS:
        return slot
    msgs = row.get("prompt") or row.get("messages") or []
    for msg in msgs:
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = str(msg.get("content", ""))
            for candidate in TIME_SLOTS:
                if f"({candidate})" in content:
                    return candidate
    return "unknown"


def _normalize_prompt_messages(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    user_text = ""
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "user":
            user_text = str(msg.get("content", "")).strip()
            break
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_text},
    ]


def _extract_val_texts(val_records: list[dict[str, Any]] | None) -> set[str]:
    texts: set[str] = set()
    for rec in val_records or []:
        msgs = rec.get("messages") or []
        if msgs and isinstance(msgs[-1], dict) and msgs[-1].get("role") == "assistant":
            txt = str(msgs[-1].get("content", "")).strip().lower()
            if txt:
                texts.add(txt)
    return texts


def assemble_onpolicy_dpo(
    judged_rows: list[dict[str, Any]],
    safety_rows: list[dict[str, Any]] | None = None,
    val_records: list[dict[str, Any]] | None = None,
    *,
    target_total: int = 900,
    safety_ratio: float = 0.20,
    min_chosen_score: float = 4.0,
    min_score_margin: float = 1.0,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build balanced On-policy DPO pairs validated by QualityGate + anti-forgetting anchors."""
    rng = random.Random(seed)
    gate = QualityGate(reject_fixed_time=True, motif_cooldown_window=0)
    val_texts = _extract_val_texts(val_records)

    stats: Counter[str] = Counter()
    onpolicy_by_slot: dict[str, list[dict[str, Any]]] = {slot: [] for slot in TIME_SLOTS}
    seen_pairs: set[tuple[str, str]] = set()

    for row in judged_rows:
        slot = _extract_slot(row)
        if slot not in TIME_SLOTS:
            stats["skipped_invalid_slot"] += 1
            continue

        raw_messages = row.get("messages") or row.get("prompt") or []
        prompt_msgs = _normalize_prompt_messages(raw_messages)
        if not prompt_msgs[1]["content"]:
            stats["skipped_empty_prompt"] += 1
            continue

        anchor = str(row.get("anchor_quote") or "").strip()
        recent = [anchor] if anchor else []

        raw_chosen = str(row.get("chosen") or "").strip()
        raw_rejected = str(row.get("rejected") or "").strip()
        candidates = [str(c).strip() for c in (row.get("candidates") or []) if str(c).strip()]

        # Tier 1: auto-detect any QualityGate-failing M_sft candidate as a hard on-policy negative
        hard_failed: list[tuple[str, tuple[str, ...]]] = []
        for cand in candidates:
            verdict = gate.check(cand, recent_quotes=recent)
            if not verdict.passed:
                hard_failed.append((cand, verdict.reasons))

        chosen_verdict = gate.check(raw_chosen, recent_quotes=recent)
        if not chosen_verdict.passed:
            stats["skipped_chosen_failed_gate"] += 1
            continue
        chosen_clean = chosen_verdict.cleaned_text
        if chosen_clean.lower() in val_texts:
            stats["skipped_val_leakage"] += 1
            continue

        # Choose the strongest real negative: prefer explicit judge rejected if present,
        # or fall back to any QualityGate-failing M_sft candidate
        rejected_text = raw_rejected
        rejected_is_hard = False
        hard_reasons: tuple[str, ...] = ()
        if rejected_text:
            rej_verdict = gate.check(rejected_text, recent_quotes=recent)
            if not rej_verdict.passed:
                rejected_is_hard = True
                hard_reasons = rej_verdict.reasons
            else:
                rejected_text = rej_verdict.cleaned_text
        elif hard_failed:
            rejected_text, hard_reasons = hard_failed[0]
            rejected_is_hard = True

        if not rejected_text:
            stats["skipped_missing_rejected"] += 1
            continue

        if clean_quote_text(rejected_text).lower() == chosen_clean.lower():
            stats["skipped_identical_pair"] += 1
            continue

        if not rejected_is_hard and text_similarity(chosen_clean, rejected_text) >= 0.85:
            stats["skipped_near_identical_pair"] += 1
            continue

        chosen_score = row.get("chosen_score")
        rejected_score = row.get("rejected_score")
        if not rejected_is_hard and chosen_score is not None and rejected_score is not None:
            try:
                c_val = float(chosen_score)
                r_val = float(rejected_score)
            except (TypeError, ValueError):
                c_val, r_val = min_chosen_score, 0.0
            if c_val < min_chosen_score or (c_val - r_val) < min_score_margin:
                stats["skipped_low_margin"] += 1
                continue

        pair_key = (chosen_clean.lower(), rejected_text.lower())
        if pair_key in seen_pairs:
            stats["skipped_duplicate_pair"] += 1
            continue
        seen_pairs.add(pair_key)

        error_type = str(row.get("error_type") or "").strip()
        if not error_type:
            error_type = f"hard_gate:{hard_reasons[0]}" if hard_reasons else "soft_onpolicy"

        onpolicy_by_slot[slot].append(
            {
                "prompt": prompt_msgs,
                "chosen": [{"role": "assistant", "content": chosen_clean}],
                "rejected": [{"role": "assistant", "content": rejected_text}],
                "meta": {
                    "time_slot": slot,
                    "turn_kind": str(row.get("turn_kind") or ("continuation" if anchor else "opening")),
                    "source": "onpolicy",
                    "error_type": error_type,
                    "hard_gate_fail": rejected_is_hard,
                    "topic_hint": row.get("topic_hint"),
                },
            }
        )
        stats["accepted_onpolicy"] += 1

    # Balance on-policy pairs across 4 slots + mix ~safety_ratio anti-forgetting safety anchors
    per_slot_total = max(1, target_total // len(TIME_SLOTS))
    safety_per_slot_target = round(per_slot_total * max(0.0, min(0.5, safety_ratio)))
    onpolicy_per_slot_cap = max(1, per_slot_total - safety_per_slot_target)

    safety_by_slot: dict[str, list[dict[str, Any]]] = {slot: [] for slot in TIME_SLOTS}
    for srow in safety_rows or []:
        slot = _extract_slot(srow)
        if slot not in TIME_SLOTS:
            continue
        meta = srow.get("meta") or {}
        rej_type = str(meta.get("rejection_type") or "")
        if _SAFETY_REJECTION_TYPES and rej_type and rej_type not in _SAFETY_REJECTION_TYPES:
            continue
        chosen_list = srow.get("chosen") or []
        rejected_list = srow.get("rejected") or []
        if not chosen_list or not rejected_list:
            continue
        c_txt = str(chosen_list[0].get("content", "")).strip()
        r_txt = str(rejected_list[0].get("content", "")).strip()
        if not c_txt or not r_txt or c_txt.lower() in val_texts:
            continue
        if not gate.check(c_txt).passed:
            continue
        pair_key = (c_txt.lower(), r_txt.lower())
        if pair_key in seen_pairs:
            continue
        seen_pairs.add(pair_key)
        safety_by_slot[slot].append(
            {
                "prompt": _normalize_prompt_messages(srow.get("prompt") or []),
                "chosen": [{"role": "assistant", "content": c_txt}],
                "rejected": [{"role": "assistant", "content": r_txt}],
                "meta": {
                    "time_slot": slot,
                    "turn_kind": str(meta.get("turn_kind") or "opening"),
                    "source": "safety_anchor",
                    "error_type": rej_type or "safety_anchor",
                    "hard_gate_fail": True,
                },
            }
        )

    final_pairs: list[dict[str, Any]] = []
    for slot in TIME_SLOTS:
        onp = onpolicy_by_slot[slot]
        rng.shuffle(onp)
        picked_onp = onp[:onpolicy_per_slot_cap]

        saf = safety_by_slot[slot]
        rng.shuffle(saf)
        # Keep safety share bounded even when on-policy count is smaller than target
        dynamic_safety_cap = (
            min(
                safety_per_slot_target,
                max(1, round(len(picked_onp) * safety_ratio / max(0.05, 1.0 - safety_ratio))),
            )
            if picked_onp and safety_ratio > 0
            else 0
        )
        picked_saf = saf[:dynamic_safety_cap]

        final_pairs.extend(picked_onp)
        final_pairs.extend(picked_saf)

    rng.shuffle(final_pairs)

    summary = {
        "total_pairs": len(final_pairs),
        "slots": dict(Counter(p["meta"]["time_slot"] for p in final_pairs)),
        "sources": dict(Counter(p["meta"]["source"] for p in final_pairs)),
        "error_types": dict(Counter(p["meta"]["error_type"] for p in final_pairs)),
        "filter_stats": dict(stats),
    }
    return final_pairs, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Assemble validated On-policy DPO dataset")
    parser.add_argument(
        "--judged",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "onpolicy_judged.jsonl",
        help="Judged on-policy JSONL produced by training/colab_judge_curate.ipynb",
    )
    parser.add_argument(
        "--safety-dpo",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "dpo.jsonl",
    )
    parser.add_argument(
        "--val-input",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "val_curated.jsonl",
    )
    parser.add_argument("--target-total", type=int, default=900)
    parser.add_argument("--safety-ratio", type=float, default=0.20)
    parser.add_argument("--min-chosen-score", type=float, default=4.0)
    parser.add_argument("--min-score-margin", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--out",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "dpo_onpolicy.jsonl",
    )
    args = parser.parse_args(argv)

    judged_rows = _read_jsonl(args.judged)
    safety_rows = _read_jsonl(args.safety_dpo) if args.safety_dpo and args.safety_dpo.is_file() else []
    val_rows = _read_jsonl(args.val_input) if args.val_input and args.val_input.is_file() else []

    pairs, summary = assemble_onpolicy_dpo(
        judged_rows,
        safety_rows,
        val_rows,
        target_total=args.target_total,
        safety_ratio=args.safety_ratio,
        min_chosen_score=args.min_chosen_score,
        min_score_margin=args.min_score_margin,
        seed=args.seed,
    )
    _write_jsonl(args.out, pairs)
    summary_path = args.out.with_name("dpo_onpolicy_summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
