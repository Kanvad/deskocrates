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

# Schema-demo rejected examples grouped by failure mode for DPO dataset authoring.
# Replace these with real model-generated negatives before running production DPO.
DPO_REJECTED_BY_CATEGORY: dict[str, tuple[str, ...]] = {
    "cliche": (
        "Cuộc sống là một hành trình dài nên hãy cố lên và đừng bao giờ bỏ cuộc dù khó khăn đến đâu.",
        "Mỗi ngày là một cơ hội mới để bạn tỏa sáng theo cách của bạn, hãy tin vào bản thân nhé.",
        "Thất bại là mẹ thành công nên mọi chuyện rồi sẽ ổn, sau cơn mưa trời lại sáng thôi.",
        "Hãy sống trọn từng khoảnh khắc và nỗ lực sẽ được đền đáp xứng đáng trong tương lai.",
    ),
    "wrong_slot": (
        "Đêm đã rất khuya rồi, hãy tắt đèn đi ngủ sớm để ngày mai tỉnh táo làm việc tốt hơn nhé.",
        "Bữa trưa vừa xong khiến mí mắt nặng trĩu, thôi cứ úp mặt xuống bàn ngủ một giấc ngắn đã.",
        "Buổi sáng mới bắt đầu, hãy uống ngay ly cà phê thật đậm để chinh phục toàn bộ danh sách việc.",
    ),
    "machine_translation": (
        "Trong một thế giới nơi mà sự bận rộn là điều hiển nhiên, chúng ta nên tìm thấy sự bình yên bên trong chính mình.",
        "Hãy nhớ rằng thời gian là một tài nguyên quý giá mà một khi đã đi qua thì sẽ không bao giờ quay trở lại được nữa.",
        "Việc duy trì một thái độ tích cực đối với các thử thách hàng ngày sẽ mang lại kết quả tuyệt vời cho tâm trí bạn.",
    ),
    "bad_format": (
        "\"Câu triết lý hôm nay: Hãy hít thở sâu rồi tiếp tục bước tiếp.\"",
        "Dưới đây là câu nói dành cho bạn:\n- Hôm nay làm việc chậm thôi nhưng đừng quên mỉm cười.",
        "Câu triết lý: Đời người giống như một tách trà đắng, uống rồi sẽ thấy ngọt ngào hơn thôi ✨",
    ),
}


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
    """Build schema-demo (prompt, chosen, rejected) pairs across failure categories.

    NOTE: This is a schema template only. For production DPO, replace rejected outputs
    with actual sampled failures from the SFT checkpoint.
    """
    rng = random.Random(seed)
    categories = tuple(DPO_REJECTED_BY_CATEGORY.keys())
    pairs: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        msgs = rec["messages"]
        category = categories[idx % len(categories)]
        rejected_text = rng.choice(DPO_REJECTED_BY_CATEGORY[category])
        meta = dict(rec.get("meta", {}))
        meta["dpo_schema_demo"] = True
        meta["rejected_category"] = category
        pairs.append(
            {
                "prompt": [msgs[0], msgs[1]],
                "chosen": [msgs[2]],
                "rejected": [{"role": "assistant", "content": rejected_text}],
                "meta": meta,
            }
        )
    return pairs


def _base_arc_group(rec: dict[str, Any], fallback_idx: int) -> str:
    meta = rec.get("meta")
    if isinstance(meta, dict):
        arc_id = str(meta.get("arc_id", "")).strip()
        if arc_id:
            # Group transition records with their destination arc so no beat leaks across splits
            return arc_id.split("__to__")[-1]
    return f"__row_{fallback_idx}"


def split_arcs_stratified(
    arcs: list[Arc],
    val_ratio: float = 0.1,
    seed: int = 42,
) -> tuple[list[Arc], list[Arc]]:
    """Split Arc objects by time_slot so all beats of an arc stay in one split."""
    rng = random.Random(seed)
    by_slot: dict[str, list[Arc]] = {}
    for arc in arcs:
        by_slot.setdefault(arc.time_slot, []).append(arc)

    train_arcs: list[Arc] = []
    val_arcs: list[Arc] = []
    for slot_arcs in by_slot.values():
        items = list(slot_arcs)
        rng.shuffle(items)
        val_count = max(1, int(round(len(items) * val_ratio))) if len(items) > 1 else 0
        val_arcs.extend(items[:val_count])
        train_arcs.extend(items[val_count:])

    return train_arcs, val_arcs


def stratified_split(
    records: list[dict[str, Any]],
    val_ratio: float = 0.1,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Group-stratified split by arc_id (0% arc leakage between train and val)."""
    rng = random.Random(seed)
    groups_by_slot: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for idx, rec in enumerate(records):
        slot = str(rec.get("meta", {}).get("time_slot", "unknown"))
        group_id = _base_arc_group(rec, idx)
        groups_by_slot.setdefault(slot, {}).setdefault(group_id, []).append(rec)

    train: list[dict[str, Any]] = []
    val: list[dict[str, Any]] = []
    for slot_groups in groups_by_slot.values():
        group_ids = list(slot_groups.keys())
        rng.shuffle(group_ids)
        val_count = max(1, int(round(len(group_ids) * val_ratio))) if len(group_ids) > 1 else 0
        val_ids = set(group_ids[:val_count])
        for gid, grp_records in slot_groups.items():
            if gid in val_ids:
                val.extend(grp_records)
            else:
                train.extend(grp_records)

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
    train_arcs, val_arcs = split_arcs_stratified(arcs, val_ratio=args.val_ratio, seed=args.seed)
    # Generate transitions strictly inside each split to guarantee 0% leakage.
    train_rows = build_records_from_arcs(train_arcs, seed=args.seed, include_transitions=True)
    val_rows = build_records_from_arcs(val_arcs, seed=args.seed + 1, include_transitions=True)
    if args.extra_jsonl:
        extra_train, extra_val = stratified_split(
            _load_extra_jsonl(args.extra_jsonl),
            val_ratio=args.val_ratio,
            seed=args.seed,
        )
        train_rows.extend(extra_train)
        val_rows.extend(extra_val)
    rng = random.Random(args.seed)
    rng.shuffle(train_rows)
    rng.shuffle(val_rows)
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
