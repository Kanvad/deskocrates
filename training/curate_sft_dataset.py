#!/usr/bin/env python3
"""Curate high-signal SFT datasets with motif caps, optional judge scores, and topic hints."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.context import TIME_SLOTS, VOICE_PROFILES
from core.providers.base import SYSTEM_PROMPT
from core.quality_gate import (
    OVERUSED_MOTIFS,
    QualityGate,
    count_sentences,
    tokenize,
)
from training.validate_dataset import validate_records

# Phrases that often signal stiff, bureaucratic, or over-written AI prose.
_STIFF_AI_PHRASES: tuple[str, ...] = (
    "tiền đề pháp lý",
    "tư duy chiến lược",
    "quy luật vật lý",
    "vùng vỏ não",
    "hạch toán",
    "chỉ số hiệu suất",
    "cơ chế vận hành",
    "hệ sinh thái",
    "giải trình với",
    "điều khoản hợp đồng",
    "biên bản nghiệm thu",
    "nhân sự cấp cao",
    "tiến độ dự án",
    "quy trình hành chính",
)

_MOTIF_REGEXES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (motif, re.compile(rf"(?<!\w){re.escape(motif)}(?!\w)", flags=re.IGNORECASE | re.UNICODE))
    for motif in OVERUSED_MOTIFS
)

_PLAIN_OPENING_LINE = "Hãy mở một suy nghĩ mới đúng giọng khung giờ này."


def compute_record_id(slot: str, text: str) -> str:
    """Stable content hash used to join external judge scores back to SFT rows."""
    norm = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha1(f"{slot}\n{norm}".encode("utf-8")).hexdigest()[:16]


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
    for msg in rec.get("messages") or []:
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = str(msg.get("content", ""))
            for slot in TIME_SLOTS:
                if f"({slot})" in content:
                    return slot
    return "unknown"


def _extract_assistant(rec: dict[str, Any]) -> str:
    msgs = rec.get("messages") or []
    if msgs and isinstance(msgs[-1], dict) and msgs[-1].get("role") == "assistant":
        return str(msgs[-1].get("content", "")).strip()
    return ""


def _extract_user(rec: dict[str, Any]) -> str:
    for msg in rec.get("messages") or []:
        if isinstance(msg, dict) and msg.get("role") == "user":
            return str(msg.get("content", ""))
    return ""


def _base_arc_id(rec: dict[str, Any]) -> str:
    arc_id = str((rec.get("meta") or {}).get("arc_id", "")).strip()
    return arc_id.split("__to__")[-1] if arc_id else ""


def _all_arc_ids(rec: dict[str, Any]) -> set[str]:
    arc_id = str((rec.get("meta") or {}).get("arc_id", "")).strip()
    if not arc_id:
        return set()
    return {part for part in arc_id.split("__to__") if part}


def _find_motifs(text: str) -> tuple[str, ...]:
    return tuple(motif for motif, pat in _MOTIF_REGEXES if pat.search(text))


def score_record_heuristic(rec: dict[str, Any]) -> float:
    """Compute a deterministic style-quality heuristic score (higher = crisper, more natural)."""
    text = _extract_assistant(rec)
    words = tokenize(text)
    n_words = len(words)
    sentences = count_sentences(text)
    meta = rec.get("meta") or {}
    lowered = text.lower()

    score = 3.0

    # Reward crisp desktop-notification lengths (12-24 words); penalize long run-on prose
    if 12 <= n_words <= 22:
        score += 1.25
    elif 23 <= n_words <= 26:
        score += 0.60
    elif 27 <= n_words <= 30:
        score -= 0.15
    elif n_words > 30:
        score -= 0.85

    # Reward punchy 2-sentence setup + twist cadence
    if sentences == 2:
        score += 0.45

    # Penalize overly bureaucratic / stiff AI-like wording
    stiff_hits = sum(1 for phrase in _STIFF_AI_PHRASES if phrase in lowered)
    score -= 0.90 * stiff_hits

    # Penalize excessive comma chains (sign of bloated single-sentence prose)
    comma_count = text.count(",")
    if comma_count >= 3:
        score -= 0.45 * (comma_count - 2)

    # Prefer beats 1..3 matching runtime MAX_AI_THREAD_LEN = 3
    beat_index = meta.get("beat_index")
    if isinstance(beat_index, int) and beat_index > 3:
        score -= 0.40

    # Prefer openings with rich topic metadata so topic_hint alignment works well
    if meta.get("turn_kind") == "opening" and meta.get("topic"):
        score += 0.20

    # Slight penalty for packing multiple overused motifs in the same sentence
    motif_count = len(_find_motifs(text))
    if motif_count >= 2:
        score -= 0.35 * (motif_count - 1)

    return round(score, 4)


def load_judge_scores(path: Path) -> dict[str, float]:
    """Load Colab Pro judge scores keyed by record_id (or fallback normalized text)."""
    scores: dict[str, float] = {}
    for row in _read_jsonl(path):
        raw_score = row.get("score")
        if raw_score is None:
            sub = [
                float(row[k])
                for k in ("wit", "natural_vi", "slot_fit", "concise")
                if isinstance(row.get(k), (int, float))
            ]
            if not sub:
                continue
            raw_score = sum(sub) / len(sub)
        try:
            val = float(raw_score)
        except (TypeError, ValueError):
            continue

        rid = str(row.get("record_id") or row.get("id") or "").strip()
        if rid:
            scores[rid] = val
        slot = str(row.get("time_slot") or "").strip()
        text = str(row.get("text") or "").strip()
        if slot and text:
            scores[compute_record_id(slot, text)] = val
    return scores


def inject_topic_hint_into_record(
    rec: dict[str, Any],
    *,
    apply_hint: bool,
) -> dict[str, Any]:
    """Normalize system/user prompt and optionally attach runtime-exact topic_hint on openings."""
    meta = dict(rec.get("meta") or {})
    slot = _extract_slot(rec)
    user_text = _extract_user(rec)
    assistant_text = _extract_assistant(rec)
    topic = str(meta.get("topic") or "").strip().rstrip(".")
    turn_kind = str(meta.get("turn_kind") or ("opening" if "Các câu gần nhất" not in user_text else "continuation"))

    if turn_kind == "opening" and "Các câu gần nhất" not in user_text:
        voice = VOICE_PROFILES[slot]
        if apply_hint and topic:
            closing = (
                f"Hãy mở một suy nghĩ mới đúng giọng khung giờ này, "
                f"lấy cảm hứng từ góc nhìn: {topic}."
            )
            meta["topic_hint_applied"] = True
        else:
            closing = _PLAIN_OPENING_LINE
            meta["topic_hint_applied"] = False
        user_text = (
            f"Khung giờ: {voice.label} ({slot}).\n"
            f"Giọng điệu bắt buộc: {voice.style_instructions}\n"
            f"{closing}"
        )

    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": assistant_text},
        ],
        "meta": meta,
    }


def curate_slot_records(
    records: list[dict[str, Any]],
    *,
    target_count: int,
    max_motif_count: int,
    judge_scores: dict[str, float] | None = None,
    min_judge_score: float = 4.0,
    topic_hint_ratio: float = 0.70,
    target_opening_ratio: float = 0.42,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Select top-ranked records for a single slot while enforcing motif caps and turn balance."""
    rng = random.Random(seed)
    gate = QualityGate(reject_fixed_time=True, motif_cooldown_window=0)

    scored: list[tuple[float, float, int, dict[str, Any]]] = []
    for idx, rec in enumerate(records):
        slot = _extract_slot(rec)
        text = _extract_assistant(rec)
        if slot not in TIME_SLOTS or not text:
            continue
        if not gate.check(text).passed:
            continue

        rid = compute_record_id(slot, text)
        heur = score_record_heuristic(rec)
        j_score = judge_scores.get(rid) if judge_scores else None
        if judge_scores is not None and j_score is not None:
            combined = j_score * 2.0 + heur * 0.55
        else:
            combined = heur
        scored.append((combined, j_score if j_score is not None else -1.0, idx, rec))

    # Deterministic tie-breaking with small seeded jitter on equal scores
    scored.sort(key=lambda item: (item[0], rng.random()), reverse=True)

    selected: list[dict[str, Any]] = []
    selected_indices: set[int] = set()
    motif_counts: Counter[str] = Counter()

    def _is_opening(rec: dict[str, Any]) -> bool:
        meta = rec.get("meta") or {}
        if meta.get("turn_kind") == "opening":
            return True
        return "Các câu gần nhất" not in _extract_user(rec)

    def _has_topic(rec: dict[str, Any]) -> bool:
        return bool(str((rec.get("meta") or {}).get("topic") or "").strip())

    def _try_add(
        candidates: list[tuple[float, float, int, dict[str, Any]]],
        *,
        limit: int,
        enforce_min_judge: bool,
        enforce_motif_cap: bool,
    ) -> None:
        added_here = 0
        for _combined, j_score, idx, rec in candidates:
            if len(selected) >= target_count or added_here >= limit:
                break
            if idx in selected_indices:
                continue
            if enforce_min_judge and judge_scores and j_score >= 0 and j_score < min_judge_score:
                continue
            text = _extract_assistant(rec)
            motifs = _find_motifs(text)
            if enforce_motif_cap and any(motif_counts[m] >= max_motif_count for m in motifs):
                continue
            selected.append(rec)
            selected_indices.add(idx)
            added_here += 1
            for m in motifs:
                motif_counts[m] += 1

    # Balance opening vs continuation so runtime gets strong coverage for both
    opening_quota = round(target_count * max(0.2, min(0.7, target_opening_ratio)))
    hinted_opening_quota = round(opening_quota * max(0.0, min(1.0, topic_hint_ratio)))
    cont_quota = max(0, target_count - opening_quota)

    openings_with_topic = [item for item in scored if _is_opening(item[3]) and _has_topic(item[3])]
    openings_all = [item for item in scored if _is_opening(item[3])]
    continuations = [item for item in scored if not _is_opening(item[3])]

    # 1. Guided-eligible openings first (so ~70% of openings teach runtime topic_hint)
    _try_add(openings_with_topic, limit=hinted_opening_quota, enforce_min_judge=True, enforce_motif_cap=True)
    # 2. Remaining openings (unguided + high-scoring)
    rem_openings = max(0, opening_quota - sum(1 for r in selected if _is_opening(r)))
    _try_add(openings_all, limit=rem_openings, enforce_min_judge=True, enforce_motif_cap=True)
    # 3. Continuations
    _try_add(continuations, limit=cont_quota, enforce_min_judge=True, enforce_motif_cap=True)
    # 4. Fill any remaining slots relaxing judge threshold then motif cap
    if len(selected) < target_count:
        _try_add(scored, limit=target_count - len(selected), enforce_min_judge=True, enforce_motif_cap=True)
    if len(selected) < target_count:
        _try_add(scored, limit=target_count - len(selected), enforce_min_judge=False, enforce_motif_cap=True)
    if len(selected) < target_count:
        _try_add(scored, limit=target_count - len(selected), enforce_min_judge=False, enforce_motif_cap=False)

    # Apply topic_hint to ~topic_hint_ratio of openings (capped by eligible topic-annotated rows)
    total_openings = sum(1 for r in selected if _is_opening(r))
    eligible_openings = [
        i for i, rec in enumerate(selected) if _is_opening(rec) and _has_topic(rec)
    ]
    rng.shuffle(eligible_openings)
    hint_quota = min(len(eligible_openings), round(total_openings * max(0.0, min(1.0, topic_hint_ratio))))
    hinted_indices = set(eligible_openings[:hint_quota])

    curated = [
        inject_topic_hint_into_record(rec, apply_hint=(i in hinted_indices))
        for i, rec in enumerate(selected)
    ]
    rng.shuffle(curated)
    return curated


def curate_sft_datasets(
    train_records: list[dict[str, Any]],
    val_records: list[dict[str, Any]] | None = None,
    *,
    target_per_slot: int = 550,
    val_per_slot: int = 70,
    max_motif_ratio: float = 0.025,
    judge_scores: dict[str, float] | None = None,
    min_judge_score: float = 4.0,
    topic_hint_ratio: float = 0.70,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Curate balanced train & val SFT splits with zero arc leakage and runtime prompt parity."""
    val_arc_ids: set[str] = set()
    val_texts: set[str] = set()
    if val_records:
        for rec in val_records:
            val_arc_ids.update(_all_arc_ids(rec))
            val_texts.add(_extract_assistant(rec).lower())

    filtered_train = [
        rec
        for rec in train_records
        if not (_all_arc_ids(rec) & val_arc_ids)
        and _extract_assistant(rec).lower() not in val_texts
    ]

    total_train_target = target_per_slot * len(TIME_SLOTS)
    # Per-slot motif cap distributes the global 2.5% cap fairly across 4 slots
    per_slot_motif_cap = max(4, round((total_train_target * max_motif_ratio) / len(TIME_SLOTS)))

    curated_train: list[dict[str, Any]] = []
    curated_val: list[dict[str, Any]] = []

    for offset, slot in enumerate(TIME_SLOTS):
        slot_train = [r for r in filtered_train if _extract_slot(r) == slot]
        curated_train.extend(
            curate_slot_records(
                slot_train,
                target_count=target_per_slot,
                max_motif_count=per_slot_motif_cap,
                judge_scores=judge_scores,
                min_judge_score=min_judge_score,
                topic_hint_ratio=topic_hint_ratio,
                seed=seed + offset,
            )
        )
        if val_records:
            slot_val = [r for r in val_records if _extract_slot(r) == slot]
            val_cap = max(3, round((val_per_slot * len(TIME_SLOTS) * max_motif_ratio) / len(TIME_SLOTS)))
            curated_val.extend(
                curate_slot_records(
                    slot_val,
                    target_count=min(val_per_slot, len(slot_val)),
                    max_motif_count=val_cap,
                    judge_scores=judge_scores,
                    min_judge_score=min_judge_score,
                    topic_hint_ratio=topic_hint_ratio,
                    seed=seed + 100 + offset,
                )
            )

    rng = random.Random(seed)
    rng.shuffle(curated_train)
    rng.shuffle(curated_val)

    train_report = validate_records(curated_train, similarity_threshold=0.55)
    curated_train = train_report.cleaned_records

    val_report = validate_records(curated_val, similarity_threshold=0.55) if curated_val else None
    if val_report is not None:
        curated_val = val_report.cleaned_records

    def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
        if not rows:
            return {"count": 0}
        word_lens = [len(tokenize(_extract_assistant(r))) for r in rows]
        openings = [r for r in rows if (r.get("meta") or {}).get("turn_kind") == "opening"]
        hinted = sum(1 for r in openings if (r.get("meta") or {}).get("topic_hint_applied"))
        motif_counter: Counter[str] = Counter()
        for r in rows:
            for m in _find_motifs(_extract_assistant(r)):
                motif_counter[m] += 1
        return {
            "count": len(rows),
            "slots": dict(Counter(_extract_slot(r) for r in rows)),
            "openings": len(openings),
            "openings_with_topic_hint": hinted,
            "openings_topic_hint_pct": round(100.0 * hinted / max(1, len(openings)), 1),
            "words_min": min(word_lens),
            "words_median": median(word_lens),
            "words_max": max(word_lens),
            "short_quotes_le_22w": sum(1 for w in word_lens if w <= 22),
            "short_quotes_pct": round(100.0 * sum(1 for w in word_lens if w <= 22) / len(rows), 1),
            "two_sentence_pct": round(
                100.0 * sum(1 for r in rows if count_sentences(_extract_assistant(r)) == 2) / len(rows),
                1,
            ),
            "top_motifs": motif_counter.most_common(10),
        }

    train_arcs = {aid for r in curated_train for aid in _all_arc_ids(r)}
    val_arcs = {aid for r in curated_val for aid in _all_arc_ids(r)}
    summary = {
        "used_judge_scores": judge_scores is not None,
        "train": _summarize(curated_train),
        "val": _summarize(curated_val),
        "leakage_check": {
            "shared_arc_ids": len(train_arcs & val_arcs),
            "exact_text_overlap": len(
                {_extract_assistant(r).lower() for r in curated_train}
                & {_extract_assistant(r).lower() for r in curated_val}
            ),
        },
    }
    return curated_train, curated_val, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Curate high-signal SFT dataset for Deskocrates")
    parser.add_argument(
        "--input",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "train_clean.jsonl",
    )
    parser.add_argument(
        "--val-input",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated" / "val.jsonl",
    )
    parser.add_argument(
        "--scores",
        type=Path,
        default=None,
        help="Optional judge scores JSONL exported by training/colab_judge_curate.ipynb",
    )
    parser.add_argument("--target-per-slot", type=int, default=550)
    parser.add_argument("--val-per-slot", type=int, default=70)
    parser.add_argument("--max-motif-ratio", type=float, default=0.025)
    parser.add_argument("--min-judge-score", type=float, default=4.0)
    parser.add_argument("--topic-hint-ratio", type=float, default=0.70)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated",
    )
    args = parser.parse_args(argv)

    train_raw = _read_jsonl(args.input)
    val_raw = _read_jsonl(args.val_input) if args.val_input and args.val_input.is_file() else []
    judge_scores = load_judge_scores(args.scores) if args.scores and args.scores.is_file() else None

    curated_train, curated_val, summary = curate_sft_datasets(
        train_raw,
        val_raw,
        target_per_slot=args.target_per_slot,
        val_per_slot=args.val_per_slot,
        max_motif_ratio=args.max_motif_ratio,
        judge_scores=judge_scores,
        min_judge_score=args.min_judge_score,
        topic_hint_ratio=args.topic_hint_ratio,
        seed=args.seed,
    )

    _write_jsonl(args.out_dir / "train_curated.jsonl", curated_train)
    if curated_val:
        _write_jsonl(args.out_dir / "val_curated.jsonl", curated_val)
    (args.out_dir / "curated_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
