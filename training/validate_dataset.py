#!/usr/bin/env python3
"""Validate and near-deduplicate ChatML JSONL datasets before Colab fine-tuning."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.context import TIME_SLOTS, VOICE_PROFILES
from core.quality_gate import QualityGate, count_sentences, ngram_set, tokenize


@dataclass
class ValidationReport:
    total_rows: int
    valid_rows: int
    rejected_schema: int
    rejected_stale_prompt: int
    rejected_quality: int
    rejected_fixed_time: int
    rejected_duplicate: int
    slot_counts: dict[str, int]
    sentence_counts: dict[int, int]
    short_quote_count: int
    overused_prefixes: list[tuple[str, int, float]]
    cleaned_records: list[dict[str, Any]]
    sample_errors: list[str]


def _extract_user_text(record: dict[str, Any]) -> str:
    messages = record.get("messages") or []
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "user":
            return str(msg.get("content", ""))
    return ""


def _check_stale_prompt(record: dict[str, Any]) -> list[str]:
    """Detect legacy 5-slot or stateful prompt fields incompatible with Rolling Pool runtime."""
    issues: list[str] = []
    meta = record.get("meta")
    if isinstance(meta, dict):
        raw_slot = meta.get("time_slot")
        if raw_slot is not None and raw_slot not in TIME_SLOTS:
            issues.append(f"invalid_slot:{raw_slot}")

    user_text = _extract_user_text(record)
    if "Ngày:" in user_text:
        issues.append("stale_weekday_prompt")
    if "Thời lượng ngồi máy:" in user_text:
        issues.append("stale_uptime_prompt")
    if "(late_night)" in user_text:
        issues.append("stale_late_night_prompt")
    if user_text.count("\n- ") > 1:
        issues.append("too_many_prior_quotes")
    if "(evening)" in user_text and "Giọng điệu bắt buộc:" in user_text:
        expected_evening = VOICE_PROFILES["evening"].style_instructions
        if expected_evening not in user_text:
            issues.append("stale_evening_style")
    return issues


def _extract_assistant_text(record: dict[str, Any]) -> str | None:
    messages = record.get("messages")
    if not isinstance(messages, list) or len(messages) < 2:
        return None
    last = messages[-1]
    if not isinstance(last, dict) or last.get("role") != "assistant":
        return None
    content = last.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    return content.strip()


def _extract_slot(record: dict[str, Any]) -> str:
    meta = record.get("meta")
    if isinstance(meta, dict) and meta.get("time_slot") in TIME_SLOTS:
        return str(meta["time_slot"])
    messages = record.get("messages") or []
    user_text = ""
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "user":
            user_text = str(msg.get("content", ""))
            break
    for slot in TIME_SLOTS:
        if f"({slot})" in user_text or f": {slot}" in user_text:
            return slot
    return "unknown"


def validate_records(
    records: list[dict[str, Any]],
    similarity_threshold: float = 0.55,
    max_prefix_ratio: float = 0.02,
    reject_fixed_time: bool = True,
    reject_stale_prompt: bool = True,
) -> ValidationReport:
    gate = QualityGate(
        max_similarity=similarity_threshold,
        reject_fixed_time=reject_fixed_time,
    )
    cleaned: list[dict[str, Any]] = []
    accepted_lower: set[str] = set()
    accepted_features: list[tuple[frozenset[str], frozenset[tuple[str, ...]]]] = []
    bigram_index: dict[tuple[str, ...], list[int]] = defaultdict(list)
    prefix_counts: Counter[str] = Counter()
    slot_counts: dict[str, int] = {slot: 0 for slot in TIME_SLOTS}
    slot_counts["unknown"] = 0
    sentence_counts: dict[int, int] = {1: 0, 2: 0}
    short_quote_count = 0

    rejected_schema = 0
    rejected_stale_prompt = 0
    rejected_quality = 0
    rejected_fixed_time = 0
    rejected_duplicate = 0
    sample_errors: list[str] = []

    for idx, rec in enumerate(records, start=1):
        if not isinstance(rec, dict):
            rejected_schema += 1
            if len(sample_errors) < 10:
                sample_errors.append(f"Line {idx}: not a JSON object")
            continue

        text = _extract_assistant_text(rec)
        if text is None:
            rejected_schema += 1
            if len(sample_errors) < 10:
                sample_errors.append(f"Line {idx}: invalid ChatML messages schema")
            continue

        if reject_stale_prompt:
            prompt_issues = _check_stale_prompt(rec)
            if prompt_issues:
                rejected_stale_prompt += 1
                if len(sample_errors) < 10:
                    sample_errors.append(f"Line {idx}: stale_prompt({', '.join(prompt_issues)})")
                continue

        # Check intrinsic quality (length, emoji, cliché, fixed time) first without cross-check
        base_verdict = gate.check(text, recent_quotes=())
        if not base_verdict.passed:
            rejected_quality += 1
            if any(
                r.startswith(("fixed_weekday:", "fixed_clock_time:")) for r in base_verdict.reasons
            ):
                rejected_fixed_time += 1
            if len(sample_errors) < 10:
                sample_errors.append(f"Line {idx}: quality({', '.join(base_verdict.reasons)})")
            continue

        # Near-deduplication using pre-computed unigram/bigram sets + bigram inverted index
        turn_kind = str((rec.get("meta") or {}).get("turn_kind", ""))
        cand = base_verdict.cleaned_text
        cand_lower = cand.lower()
        cand_tokens = tokenize(cand)
        cand_uni = frozenset(cand_tokens)
        cand_bi = frozenset(ngram_set(cand_tokens, 2))
        is_dup = False
        if turn_kind != "transition":
            if cand_lower in accepted_lower:
                is_dup = True
            else:
                candidate_ids: set[int] = set()
                for bg in cand_bi:
                    candidate_ids.update(bigram_index.get(bg, ()))
                for other_id in candidate_ids:
                    other_uni, other_bi = accepted_features[other_id]
                    uni_sim = len(cand_uni & other_uni) / max(1, len(cand_uni | other_uni))
                    bi_sim = len(cand_bi & other_bi) / max(1, len(cand_bi | other_bi))
                    if (0.45 * uni_sim + 0.55 * bi_sim) >= similarity_threshold:
                        is_dup = True
                        break

        if is_dup:
            rejected_duplicate += 1
            if len(sample_errors) < 10:
                sample_errors.append(f"Line {idx}: near_duplicate")
            continue

        if turn_kind != "transition":
            accepted_lower.add(cand_lower)
            new_id = len(accepted_features)
            accepted_features.append((cand_uni, cand_bi))
            for bg in cand_bi:
                bigram_index[bg].append(new_id)
        slot = _extract_slot(rec)
        slot_counts[slot] = slot_counts.get(slot, 0) + 1

        sc = count_sentences(base_verdict.cleaned_text)
        sentence_counts[sc] = sentence_counts.get(sc, 0) + 1
        if len(cand_tokens) <= 22:
            short_quote_count += 1

        if len(cand_tokens) >= 3:
            prefix_counts[" ".join(cand_tokens[:3])] += 1

        new_rec = dict(rec)
        new_msgs = [dict(m) for m in rec["messages"]]
        new_msgs[-1]["content"] = base_verdict.cleaned_text
        new_rec["messages"] = new_msgs
        cleaned.append(new_rec)

    overused: list[tuple[str, int, float]] = []
    if len(cleaned) >= 200:
        for prefix, cnt in prefix_counts.most_common(10):
            ratio = cnt / len(cleaned)
            if ratio > max_prefix_ratio:
                overused.append((prefix, cnt, ratio))

    return ValidationReport(
        total_rows=len(records),
        valid_rows=len(cleaned),
        rejected_schema=rejected_schema,
        rejected_stale_prompt=rejected_stale_prompt,
        rejected_quality=rejected_quality,
        rejected_fixed_time=rejected_fixed_time,
        rejected_duplicate=rejected_duplicate,
        slot_counts=slot_counts,
        sentence_counts=sentence_counts,
        short_quote_count=short_quote_count,
        overused_prefixes=overused,
        cleaned_records=cleaned,
        sample_errors=sample_errors,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Kiểm định chất lượng, độ đa dạng mở câu và khử trùng lặp dataset JSONL."
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--dedup-out", type=Path, default=None)
    parser.add_argument("--similarity", type=float, default=0.55)
    parser.add_argument("--max-prefix-ratio", type=float, default=0.02)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    records: list[dict[str, Any]] = []
    for line in args.input.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        records.append(json.loads(line))

    report = validate_records(
        records,
        similarity_threshold=args.similarity,
        max_prefix_ratio=args.max_prefix_ratio,
    )

    print(f"Tổng số dòng:      {report.total_rows}")
    print(f"Hợp lệ sau lọc:    {report.valid_rows}")
    print(f"Lỗi schema:        {report.rejected_schema}")
    print(f"Prompt cũ/lệch:    {report.rejected_stale_prompt}")
    print(f"Rớt QualityGate:   {report.rejected_quality} (trong đó dính giờ/thứ: {report.rejected_fixed_time})")
    print(f"Bị trùng gần:      {report.rejected_duplicate}")
    print("Phân bổ theo khung giờ:")
    for slot in TIME_SLOTS:
        cnt = report.slot_counts.get(slot, 0)
        pct = (cnt / report.valid_rows * 100.0) if report.valid_rows else 0.0
        print(f"  - {slot:10s}: {cnt:5d} ({pct:5.1f}%)")
    if report.valid_rows:
        two_sent = report.sentence_counts.get(2, 0)
        print(
            f"Độ đa dạng nhịp:   1 câu={report.sentence_counts.get(1, 0)}, "
            f"2 câu={two_sent} ({two_sent / report.valid_rows * 100:.1f}%), "
            f"câu ngắn <=22 từ={report.short_quote_count} "
            f"({report.short_quote_count / report.valid_rows * 100:.1f}%)"
        )

    if report.overused_prefixes:
        print("Cảnh báo cụm 3 từ mở đầu lặp nhiều (> ngưỡng):")
        for prefix, cnt, ratio in report.overused_prefixes:
            print(f"  - '{prefix}': {cnt} lần ({ratio * 100:.2f}%)")

    if report.sample_errors:
        print("Một vài dòng bị loại:")
        for err in report.sample_errors:
            print(f"  - {err}")

    if report.valid_rows < 2500:
        print(
            "Khuyến nghị quy mô: Hiện có dưới 2.500 dòng hợp lệ. "
            "Mục tiêu tối ưu cho model 1.5B-1.7B là 4.000-6.000 dòng SFT sạch."
        )

    if args.dedup_out is not None:
        args.dedup_out.parent.mkdir(parents=True, exist_ok=True)
        with args.dedup_out.open("w", encoding="utf-8") as fh:
            for row in report.cleaned_records:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"Đã ghi tập sạch ra: {args.dedup_out}")

    if args.strict and (
        report.rejected_schema > 0
        or report.rejected_stale_prompt > 0
        or report.rejected_quality > 0
        or report.rejected_duplicate > 0
        or bool(report.overused_prefixes)
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
