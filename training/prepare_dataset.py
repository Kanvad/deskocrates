#!/usr/bin/env python3
"""Prepare ChatML JSONL datasets (train/val + optional DPO seed) from curated arcs."""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.arc_engine import DEFAULT_ARCS_PATH, load_arcs
from core.context import DAY_OF_WEEK_VI, TIME_SLOTS, VOICE_PROFILES
from core.models import Arc
from core.providers.base import SYSTEM_PROMPT


NEXT_SLOT_MAP: dict[str, str] = {
    "morning": "noon",
    "noon": "afternoon",
    "afternoon": "evening",
    "evening": "late_night",
    "late_night": "morning",
}

DPO_SAMPLE_CLICHES: tuple[str, ...] = (
    "Cuộc sống là một hành trình dài nên hãy cố lên và đừng bao giờ bỏ cuộc dù khó khăn đến đâu.",
    "Mỗi ngày là một cơ hội mới để bạn tỏa sáng theo cách của bạn, hãy tin vào bản thân nhé.",
    "Thất bại là mẹ thành công nên mọi chuyện rồi sẽ ổn, sau cơn mưa trời lại sáng thôi.",
    "Hãy sống trọn từng khoảnh khắc và nỗ lực sẽ được đền đáp xứng đáng trong tương lai.",
)


def _format_user_turn(
    time_slot: str,
    day_vi: str,
    session_minutes: int,
    prior_quotes: list[str],
    turn_kind: str,
) -> str:
    voice = VOICE_PROFILES[time_slot]
    lines = [
        f"Khung giờ: {voice.label} ({time_slot}).",
        f"Giọng điệu bắt buộc: {voice.style_instructions}",
        f"Ngày: {day_vi}. Thời lượng ngồi máy: {session_minutes} phút.",
    ]
    if prior_quotes:
        lines.append("Các câu gần nhất (mới nhất ở cuối):")
        for prev in prior_quotes:
            lines.append(f"- {prev}")
        if turn_kind == "transition":
            lines.append(
                "Đã chuyển sang khung giờ mới. Hãy chuyển giọng mượt sang khung giờ hiện tại, "
                "có thể gợi nhẹ dư âm câu trước nhưng không lặp từ ngữ."
            )
        else:
            lines.append(
                "Hãy viết câu tiếp theo nối mạch tự nhiên với dòng suy nghĩ trên, không lặp lại từ ngữ."
            )
    else:
        lines.append("Hãy mở một suy nghĩ mới đúng giọng khung giờ này.")
    return "\n".join(lines)


def build_records_from_arcs(
    arcs: list[Arc],
    seed: int = 42,
    include_transitions: bool = True,
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    records: list[dict[str, Any]] = []
    arcs_by_slot: dict[str, list[Arc]] = {slot: [] for slot in TIME_SLOTS}
    for arc in arcs:
        arcs_by_slot.setdefault(arc.time_slot, []).append(arc)

    for arc in arcs:
        day_vi = rng.choice(DAY_OF_WEEK_VI)
        base_minutes = rng.choice((15, 30, 60, 90, 120, 180))
        for idx, beat in enumerate(arc.beats):
            prior = list(arc.beats[max(0, idx - 3) : idx])
            turn_kind = "opening" if idx == 0 else "continuation"
            user_prompt = _format_user_turn(
                time_slot=arc.time_slot,
                day_vi=day_vi,
                session_minutes=base_minutes + idx * 30,
                prior_quotes=prior,
                turn_kind=turn_kind,
            )
            records.append(
                {
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                        {"role": "assistant", "content": beat},
                    ],
                    "meta": {
                        "time_slot": arc.time_slot,
                        "turn_kind": turn_kind,
                        "arc_id": arc.id,
                        "beat_index": idx + 1,
                    },
                }
            )

    if include_transitions:
        for slot in TIME_SLOTS:
            next_slot = NEXT_SLOT_MAP[slot]
            src_arcs = arcs_by_slot.get(slot, [])
            dst_arcs = arcs_by_slot.get(next_slot, [])
            if not src_arcs or not dst_arcs:
                continue
            for idx, dst_arc in enumerate(dst_arcs):
                src_arc = src_arcs[idx % len(src_arcs)]
                day_vi = rng.choice(DAY_OF_WEEK_VI)
                user_prompt = _format_user_turn(
                    time_slot=next_slot,
                    day_vi=day_vi,
                    session_minutes=rng.choice((90, 150, 210, 270)),
                    prior_quotes=[src_arc.beats[-1]],
                    turn_kind="transition",
                )
                records.append(
                    {
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                            {"role": "assistant", "content": dst_arc.beats[0]},
                        ],
                        "meta": {
                            "time_slot": next_slot,
                            "turn_kind": "transition",
                            "arc_id": f"{src_arc.id}__to__{dst_arc.id}",
                            "beat_index": 1,
                        },
                    }
                )

    return records


def build_dpo_seed(records: list[dict[str, Any]], seed: int = 42) -> list[dict[str, Any]]:
    """Build example (prompt, chosen, rejected) pairs showing the exact DPO schema."""
    rng = random.Random(seed)
    pairs: list[dict[str, Any]] = []
    for rec in records:
        msgs = rec["messages"]
        pairs.append(
            {
                "prompt": [msgs[0], msgs[1]],
                "chosen": [msgs[2]],
                "rejected": [{"role": "assistant", "content": rng.choice(DPO_SAMPLE_CLICHES)}],
                "meta": rec.get("meta", {}),
            }
        )
    return pairs


def stratified_split(
    records: list[dict[str, Any]],
    val_ratio: float = 0.1,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rng = random.Random(seed)
    by_slot: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        slot = str(rec.get("meta", {}).get("time_slot", "unknown"))
        by_slot.setdefault(slot, []).append(rec)

    train: list[dict[str, Any]] = []
    val: list[dict[str, Any]] = []
    for slot_records in by_slot.values():
        items = list(slot_records)
        rng.shuffle(items)
        val_count = max(1, int(round(len(items) * val_ratio))) if len(items) > 1 else 0
        val.extend(items[:val_count])
        train.extend(items[val_count:])

    rng.shuffle(train)
    rng.shuffle(val)
    return train, val


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _load_extra_jsonl(paths: list[Path]) -> list[dict[str, Any]]:
    extra: list[dict[str, Any]] = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            extra.append(json.loads(line))
    return extra


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Chuẩn hóa kho mạch và tập mở rộng thành ChatML JSONL (train/val + DPO seed)."
    )
    parser.add_argument("--arcs", type=Path, default=DEFAULT_ARCS_PATH)
    parser.add_argument("--extra-jsonl", type=Path, nargs="*", default=[])
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated",
    )
    parser.add_argument("--val-ratio", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    arcs = load_arcs(args.arcs)
    records = build_records_from_arcs(arcs, seed=args.seed, include_transitions=True)
    if args.extra_jsonl:
        records.extend(_load_extra_jsonl(args.extra_jsonl))

    train_rows, val_rows = stratified_split(records, val_ratio=args.val_ratio, seed=args.seed)
    dpo_rows = build_dpo_seed(train_rows, seed=args.seed)

    _write_jsonl(args.out_dir / "train.jsonl", train_rows)
    _write_jsonl(args.out_dir / "val.jsonl", val_rows)
    _write_jsonl(args.out_dir / "dpo_seed.jsonl", dpo_rows)

    print(f"Đã xuất {len(train_rows)} dòng train -> {args.out_dir / 'train.jsonl'}")
    print(f"Đã xuất {len(val_rows)} dòng val   -> {args.out_dir / 'val.jsonl'}")
    print(f"Đã xuất {len(dpo_rows)} cặp DPO mẫu -> {args.out_dir / 'dpo_seed.jsonl'}")
    if len(train_rows) < 2500:
        print(
            "Lưu ý: Đây mới là tập hạt giống. Để model 1.5B-1.7B phong phú dài hạn, "
            "hãy mở rộng tập train lên 4.000-6.000 dòng sạch (xem docs/dataset_guide.md)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
