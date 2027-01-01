#!/usr/bin/env python3
"""Assemble final 4-slot stateless SFT (train/val) and upgraded DPO datasets."""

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

from core.context import TIME_SLOTS, VOICE_PROFILES
from core.models import Arc
from core.providers.base import SYSTEM_PROMPT
from core.quality_gate import QualityGate, count_sentences, text_similarity, tokenize
from training.prepare_dataset import build_records_from_arcs
from training.validate_dataset import validate_records

# Hard-negative templates specifically targeting fixed clock/weekday leakage,
# flat verbosity, wrong slot tone, and robotic echoing for DPO stage 2.
DPO_FIXED_TIME_NEGATIVES: dict[str, tuple[str, ...]] = {
    "morning": (
        "Đúng chín giờ sáng thứ Hai nào ta cũng mở bảng kế hoạch dài dằng dặc rồi ngồi pha thêm cốc cà phê.",
        "Lúc tám giờ rưỡi sáng thứ Tư, hộp thư đến lại đầy những dòng tin nhắn hỏi tiến độ như hẹn trước.",
        "Sáng thứ Sáu lúc bảy giờ ba mươi, chuông báo thức vang lên như lời nhắc nhở ta sắp phải ra khỏi chăn.",
        "Vào lúc mười giờ sáng thứ Ba, toàn bộ danh sách mục tiêu đầu tuần thường bắt đầu rụng mất một nửa.",
        "Chín giờ sáng Chủ Nhật mà vẫn mở máy tính kiểm tra lịch tuần mới là biểu hiện của sự chăm chỉ hơi quá đà.",
        "Đúng 8h30 sáng thứ Năm, mười lăm thẻ trình duyệt cùng lúc mở ra để chứng minh tinh thần sẵn sàng làm việc.",
        "Lúc bảy giờ sáng thứ Hai, ly cà phê đầu tiên luôn mang trọng trách nặng nề hơn cả bảng báo cáo tuần.",
        "Tầm chín giờ kém mười sáng thứ Tư, quyết tâm dọn gọn bàn làm việc bỗng hấp dẫn hơn mọi đầu việc quan trọng.",
    ),
    "noon": (
        "Đúng mười hai giờ trưa thứ Tư, câu hỏi hôm nay ăn gì lại khiến cả nhóm đứng hình mất mười lăm phút.",
        "Lúc một giờ trưa thứ Năm, trọng lực của mặt bàn bỗng tăng gấp đôi khiến hai mí mắt không sao mở nổi.",
        "Tầm mười một rưỡi trưa thứ Hai, bộ não tự động tạm dừng mọi phép tính phức tạp để tập trung vào thực đơn.",
        "Khoảng 12h30 trưa thứ Sáu, giấc ngủ ngắn trên ghế xoay có sức hấp dẫn lớn hơn mọi kế hoạch buổi chiều.",
        "Đúng một giờ mười lăm trưa thứ Ba, ly cà phê từ tám giờ sáng đã chính thức biến thành cốc nước lọc nguội.",
        "Lúc mười hai giờ rưỡi Chủ Nhật, ăn xong bữa trưa là cơ thể lập tức đề xuất một giấc nghỉ dài không hẹn trước.",
        "Trưa thứ Năm lúc một giờ kém mười, nhìn chằm chằm vào màn hình sáng chỉ thấy từng dòng chữ trôi chậm lại.",
        "Đến 13:00 trưa thứ Hai, mọi năng lượng tích cóp từ buổi sáng đều lặng lẽ tan biến sau hai bát cơm nóng.",
    ),
    "afternoon": (
        "Lúc ba giờ chiều thứ Tư, thời gian bỗng chia hai tốc độ vừa đủ trễ việc vừa chưa đủ để tan làm.",
        "Đúng bốn giờ chiều thứ Hai, bộ não tự động chuyển sang chế độ tiết kiệm điện và nhìn đồng hồ liên tục.",
        "Khoảng 16h30 chiều thứ Năm, thông báo mời họp đột xuất hiện lên ở góc màn hình như một thử thách kiên nhẫn.",
        "Tầm năm giờ kém mười chiều thứ Sáu, sửa xong đúng một lỗi chính tả cũng mang lại cảm giác chiến thắng vang dội.",
        "Lúc bốn giờ rưỡi chiều thứ Ba, gói bánh quy trong ngăn kéo bỗng trở thành nguồn động lực duy nhất còn sót lại.",
        "Đúng ba giờ rưỡi chiều thứ Tư, ta đọc lại một dòng tin nhắn ngắn tới lần thứ tư mà vẫn chưa ghép nổi ý.",
        "Chiều thứ Năm lúc 15:30, chiếc ghế xoay là đồng minh trung thành nhất đang gánh đỡ toàn bộ ý chí cạn pin.",
        "Tới bốn giờ chiều Chủ Nhật, nỗi lo nhẹ về buổi sáng thứ Hai bắt đầu gõ cửa dù cuối tuần vẫn chưa hết.",
    ),
    "evening": (
        "Đúng tám giờ tối thứ Sáu, thao tác tắt toàn bộ báo thức mang lại cảm giác tự do không gì sánh bằng.",
        "Lúc mười giờ tối thứ Tư, ta tự hứa sẽ lên giường sớm rồi lại mở thêm một tập phim dài gần một tiếng.",
        "Khoảng 22h30 tối thứ Hai, cơn buồn ngủ vừa kéo tới trên ghế bỗng biến mất hoàn toàn khi ta đặt lưng xuống nệm.",
        "Tối thứ Năm lúc chín giờ rưỡi, việc chọn phim mất nửa tiếng chỉ để ngủ quên ngay sau phần giới thiệu mở đầu.",
        "Lúc mười một giờ tối Chủ Nhật, đầu óc bỗng hào hứng lập giáo trình đổi đời từ sáng mai thay vì đi ngủ.",
        "Đúng 21:00 tối thứ Ba, lời rủ đi cà phê đến đúng lúc ta vừa thay xong bộ đồ mặc nhà rộng rãi nhất.",
        "Tầm mười giờ rưỡi tối thứ Sáu, đặt điện thoại úp xuống bàn năm phút bỗng thấy căn phòng yên ắng dễ chịu lạ.",
        "Lúc tám giờ rưỡi tối thứ Tư, bữa cơm nóng cuối ngày hóa giải gọn gàng mọi sự bi quan còn sót từ năm giờ chiều.",
    ),
}

DPO_FLAT_VERBOSE_NEGATIVES: dict[str, tuple[str, ...]] = {
    "morning": (
        "Buổi sáng là khoảng thời gian khởi đầu một ngày mới nên chúng ta thường cảm thấy nhiều năng lượng hơn và muốn lập kế hoạch làm việc thật rõ ràng để đạt hiệu quả cao.",
        "Khi mới thức dậy và uống cà phê, nhiều người có thói quen mở rất nhiều cửa sổ trình duyệt cùng một lúc vì nghĩ rằng làm như vậy sẽ giúp xử lý công việc nhanh hơn.",
        "Việc đi làm buổi sáng đôi khi gặp kẹt xe khiến tâm trạng hơi mệt mỏi, nhưng bạn hãy giữ bình tĩnh vì đó là chuyện rất bình thường ở các thành phố lớn hiện nay.",
    ),
    "noon": (
        "Sau khi ăn trưa xong, cơ thể thường tập trung năng lượng cho hệ tiêu hóa nên cảm giác buồn ngủ xuất hiện là phản ứng sinh học hết sức tự nhiên của con người.",
        "Việc suy nghĩ trưa nay ăn món gì đôi khi tốn khá nhiều thời gian vì có quá nhiều lựa chọn xung quanh, cuối cùng mọi người vẫn hay quay lại quán ăn quen thuộc.",
        "Một giấc ngủ trưa ngắn từ mười lăm đến hai mươi phút rất tốt cho sức khỏe, giúp tinh thần tỉnh táo hơn để chuẩn bị quay lại làm việc vào buổi chiều.",
    ),
    "afternoon": (
        "Vào buổi chiều sau nhiều giờ làm việc liên tục, khả năng tập trung của não bộ thường suy giảm rõ rệt nên hiệu suất công việc không còn cao như buổi sáng nữa.",
        "Khi cảm thấy mệt mỏi vào xế chiều, việc đứng dậy uống nước lọc hoặc ăn nhẹ một chút trái cây sẽ giúp cơ thể phục hồi năng lượng và bớt căng thẳng hơn.",
        "Nhiều người thường hay nhìn đồng hồ vào cuối buổi chiều vì đã làm việc cả ngày dài và chỉ mong nhanh chóng hoàn thành nốt nhiệm vụ để trở về nhà nghỉ ngơi.",
    ),
    "evening": (
        "Buổi tối là khoảng thời gian nghỉ ngơi quý giá sau một ngày làm việc bận rộn, vì vậy chúng ta nên hạn chế dùng điện thoại trước khi ngủ để có giấc ngủ sâu hơn.",
        "Nhiều người thường có thói quen trì hoãn giờ đi ngủ vào buổi tối vì muốn dành thêm thời gian giải trí cho bản thân sau cả ngày phải tuân theo lịch trình cố định.",
        "Không gian yên tĩnh vào cuối ngày giúp con người dễ dàng thư giãn, đọc vài trang sách hoặc nghe nhạc nhẹ nhàng để giải tỏa hết áp lực của công việc ban ngày.",
    ),
}

DPO_WRONG_SLOT_NEGATIVES: dict[str, tuple[str, ...]] = {
    "morning": (
        "Đèn phòng đã dịu xuống, kéo chăn lên tận cổ và tha thứ cho những việc dang dở trước khi chìm vào giấc ngủ.",
        "Bữa cơm trưa vừa xong khiến mí mắt nặng trĩu, chỉ muốn gục đầu xuống mặt bàn làm một giấc ngắn không mộng mị.",
    ),
    "noon": (
        "Đầu ngày tinh thần đang lên cao ngút, mở ngay mười thẻ trình duyệt và vạch ra danh sách mục tiêu hoành tráng.",
        "Cả ngày dài đã khép lại, thay bộ đồ mặc nhà rộng rãi rồi tự hứa tối nay sẽ đi ngủ thật sớm.",
    ),
    "afternoon": (
        "Vừa thức dậy đã pha ngay ly cà phê đậm đặc, khí thế đầu ngày sẵn sàng chinh phục sạch sẽ mọi kế hoạch.",
        "Đêm xuống căn phòng yên ắng hẳn, ta lại mở giỏ hàng trực tuyến ngắm đủ thứ rồi tắt máy đi ngủ.",
    ),
    "evening": (
        "Nắng đầu ngày vừa rọi qua cửa sổ, danh sách việc mới tinh đang chờ ta xử lý gọn gàng trước giờ ăn trưa.",
        "Vừa ăn cơm trưa xong mà mí mắt đã sụp xuống, khoảng lặng giữa sáng và chiều sao mà buồn ngủ lạ.",
    ),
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


def _load_new_arcs(scratch_dir: Path) -> list[Arc]:
    arcs: list[Arc] = []
    for path in sorted(scratch_dir.glob("new_*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        for item in raw:
            slot = str(item["time_slot"]).strip()
            if slot not in TIME_SLOTS:
                continue
            beats = tuple(str(b).strip() for b in item["beats"] if str(b).strip())
            if len(beats) < 2:
                continue
            topic = str(item.get("topic", item["id"])).strip()
            arcs.append(
                Arc(
                    id=str(item["id"]).strip(),
                    time_slot=slot,
                    title=topic,
                    topic=topic,
                    tone=VOICE_PROFILES[slot].tone_summary,
                    beats=beats,
                )
            )
    return arcs


def _base_arc_id(rec: dict[str, Any]) -> str:
    arc_id = str((rec.get("meta") or {}).get("arc_id", "")).strip()
    return arc_id.split("__to__")[-1] if arc_id else ""


_FIXED_TIME_PREFIXES: dict[str, tuple[str, ...]] = {
    "morning": (
        "Đúng chín giờ sáng thứ Hai,",
        "Lúc tám giờ rưỡi sáng thứ Tư,",
        "Sáng thứ Sáu lúc bảy giờ ba mươi,",
        "Vào lúc tám giờ sáng thứ Ba,",
        "Tầm chín giờ kém mười sáng thứ Năm,",
        "Đúng 8h30 sáng Chủ Nhật,",
        "Lúc bảy giờ sáng thứ Sáu,",
        "Cứ đến chín giờ rưỡi sáng thứ Hai,",
    ),
    "noon": (
        "Đúng mười hai giờ trưa thứ Tư,",
        "Lúc một giờ trưa thứ Năm,",
        "Tầm mười một rưỡi trưa thứ Hai,",
        "Khoảng 12h30 trưa thứ Sáu,",
        "Đúng một giờ mười lăm trưa thứ Ba,",
        "Lúc mười hai giờ rưỡi Chủ Nhật,",
        "Cứ tầm 12:15 trưa thứ Năm,",
        "Đến một giờ kém mười trưa thứ Tư,",
    ),
    "afternoon": (
        "Lúc ba giờ chiều thứ Tư,",
        "Đúng bốn giờ chiều thứ Hai,",
        "Khoảng 16h30 chiều thứ Năm,",
        "Tầm năm giờ kém mười chiều thứ Sáu,",
        "Lúc bốn giờ rưỡi chiều thứ Ba,",
        "Đúng ba giờ rưỡi chiều thứ Tư,",
        "Chiều thứ Năm lúc 15:30,",
        "Cứ tầm bốn giờ chiều Chủ Nhật,",
    ),
    "evening": (
        "Đúng tám giờ tối thứ Sáu,",
        "Lúc mười giờ tối thứ Tư,",
        "Khoảng 22h30 tối thứ Hai,",
        "Tối thứ Năm lúc chín giờ rưỡi,",
        "Lúc mười một giờ tối Chủ Nhật,",
        "Đúng 21:00 tối thứ Ba,",
        "Tầm mười giờ rưỡi tối thứ Sáu,",
        "Cứ đến chín giờ tối thứ Tư,",
    ),
}

_SLOT_GENERIC_PHRASES: dict[str, tuple[str, ...]] = {
    "morning": ("Đầu buổi sáng", "Buổi sáng", "Sáng sớm", "Đầu ngày", "Mới sáng"),
    "noon": ("Giữa buổi trưa", "Buổi trưa", "Giữa trưa", "Sau bữa trưa", "Giờ nghỉ trưa"),
    "afternoon": ("Giữa buổi chiều", "Buổi chiều", "Xế chiều", "Cuối buổi chiều", "Cuối chiều"),
    "evening": ("Đầu buổi tối", "Buổi tối", "Tối muộn", "Cuối ngày", "Trước khi ngủ"),
}


def _make_fixed_time_negative(chosen: str, slot: str, rng: random.Random) -> str:
    """Create a natural minimal-pair fixed-time corruption of chosen for strong DPO signal."""
    prefix = rng.choice(_FIXED_TIME_PREFIXES[slot])
    for generic in _SLOT_GENERIC_PHRASES[slot]:
        if chosen.startswith(generic + ", "):
            rest = chosen[len(generic) + 2 :]
            return f"{prefix} {rest}"
        if chosen.startswith(generic + " "):
            rest = chosen[len(generic) + 1 :]
            # If generic phrase acts as grammatical subject (e.g. "Tối muộn dễ khiến..."),
            # substitute without comma so the sentence stays grammatical.
            return f"{prefix.rstrip(',')} {rest}"
    lowered_first = chosen[0].lower() + chosen[1:] if chosen else chosen
    if len(tokenize(chosen)) <= 30:
        return f"{prefix} {lowered_first}"
    return rng.choice(DPO_FIXED_TIME_NEGATIVES[slot])


def _build_echo_negative(rec: dict[str, Any]) -> str | None:
    """Create a robotic echoing negative for continuation turns."""
    user_text = rec["messages"][1]["content"]
    priors = [
        line.strip()[2:].strip()
        for line in user_text.splitlines()
        if line.strip().startswith("- ")
    ]
    if not priors:
        return None
    prior = priors[-1]
    words = prior.split()
    snippet = " ".join(words[: min(10, len(words))]).rstrip(".,!?")
    return f"Đúng như câu trước vừa nói rằng {snippet.lower()}, mọi chuyện lặp lại y hệt như vậy chẳng khác gì cả."


def _build_upgraded_dpo(
    dpo_migrated: list[dict[str, Any]],
    train_rows: list[dict[str, Any]],
    val_texts_lower: set[str],
    target_per_slot: int = 300,
    seed: int = 42,
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    gate = QualityGate(reject_fixed_time=True)

    by_slot: dict[str, list[dict[str, Any]]] = {slot: [] for slot in TIME_SLOTS}
    used_chosen: set[str] = set()
    for rec in dpo_migrated:
        slot = str((rec.get("meta") or {}).get("time_slot", ""))
        if slot not in TIME_SLOTS:
            continue
        chosen = rec["chosen"][0]["content"].strip()
        low = chosen.lower()
        if low in val_texts_lower or low in used_chosen:
            continue
        used_chosen.add(low)
        by_slot[slot].append(rec)

    # Index new high-diversity train records first (prefer 2-sentence and short <=22w quotes)
    train_by_slot: dict[str, list[dict[str, Any]]] = {slot: [] for slot in TIME_SLOTS}
    for rec in train_rows:
        slot = str((rec.get("meta") or {}).get("time_slot", ""))
        if slot not in TIME_SLOTS:
            continue
        chosen = rec["messages"][-1]["content"].strip()
        low = chosen.lower()
        if low in val_texts_lower or low in used_chosen:
            continue
        if not gate.check(chosen).passed:
            continue
        train_by_slot[slot].append(rec)

    for slot in TIME_SLOTS:
        candidates = train_by_slot[slot]
        # Prioritize new v2 diverse quotes (short / 2-sentence) for new DPO pairs
        candidates.sort(
            key=lambda r: (
                0 if "_v2_" in str(r.get("meta", {}).get("arc_id", "")) else 1,
                0 if count_sentences(r["messages"][-1]["content"]) == 2 else 1,
                len(tokenize(r["messages"][-1]["content"])),
            )
        )
        needed = max(0, target_per_slot - len(by_slot[slot]))
        neg_cycle = (
            "fixed_time_leak",
            "fixed_time_leak",
            "flat_or_verbose",
            "wrong_slot_tone",
            "thread_echo",
        )
        added = 0
        for rec in candidates:
            if added >= needed:
                break
            chosen = rec["messages"][-1]["content"].strip()
            low = chosen.lower()
            if low in used_chosen:
                continue

            neg_type = neg_cycle[added % len(neg_cycle)]
            rejected: str | None = None
            if neg_type == "thread_echo":
                rejected = _build_echo_negative(rec)
                if rejected is None:
                    neg_type = "fixed_time_leak"
            if neg_type == "fixed_time_leak":
                rejected = _make_fixed_time_negative(chosen, slot, rng)
            elif neg_type == "flat_or_verbose":
                rejected = rng.choice(DPO_FLAT_VERBOSE_NEGATIVES[slot])
            elif neg_type == "wrong_slot_tone":
                rejected = rng.choice(DPO_WRONG_SLOT_NEGATIVES[slot])

            assert rejected is not None
            meta = dict(rec.get("meta") or {})
            meta["rejection_type"] = neg_type
            by_slot[slot].append(
                {
                    "prompt": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": rec["messages"][1]["content"]},
                    ],
                    "chosen": [{"role": "assistant", "content": chosen}],
                    "rejected": [{"role": "assistant", "content": rejected}],
                    "meta": meta,
                }
            )
            used_chosen.add(low)
            added += 1

    final_dpo: list[dict[str, Any]] = []
    for slot in TIME_SLOTS:
        items = by_slot[slot][:target_per_slot]
        final_dpo.extend(items)
    rng.shuffle(final_dpo)
    return final_dpo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gộp dữ liệu cũ đã migrate với các mạch mới tạo thành bộ train/val/dpo 4 khung giờ cân bằng."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=PROJECT_ROOT / "training" / "data_generated",
    )
    parser.add_argument("--scratch-dir", type=Path, required=True)
    parser.add_argument("--train-per-slot", type=int, default=1200)
    parser.add_argument("--val-per-slot", type=int, default=120)
    parser.add_argument("--dpo-per-slot", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    rng = random.Random(args.seed)
    data_dir: Path = args.data_dir

    train_old = _read_jsonl(data_dir / "train_migrated.jsonl")
    val_old = _read_jsonl(data_dir / "val_migrated.jsonl")
    dpo_old = _read_jsonl(data_dir / "dpo_migrated.jsonl")

    new_arcs = _load_new_arcs(args.scratch_dir)
    print(f"Loaded {len(new_arcs)} new arcs from {args.scratch_dir}")

    # Split new arcs with exact val arc counts needed per slot (strictly disjoint arc_ids!)
    new_arcs_by_slot: dict[str, list[Arc]] = {slot: [] for slot in TIME_SLOTS}
    for arc in new_arcs:
        new_arcs_by_slot[arc.time_slot].append(arc)

    old_val_counts = Counter(r["meta"]["time_slot"] for r in val_old)
    new_val_arcs: list[Arc] = []
    new_train_arcs: list[Arc] = []
    for slot in TIME_SLOTS:
        slot_arcs = list(new_arcs_by_slot[slot])
        rng.shuffle(slot_arcs)
        need_val_rows = max(0, args.val_per_slot - old_val_counts[slot])
        # Each arc has 4 beats -> reserve ceil(need_val_rows / 4) + 2 buffer arcs for val
        need_val_arcs = (need_val_rows + 3) // 4 + 2 if need_val_rows > 0 else 0
        new_val_arcs.extend(slot_arcs[:need_val_arcs])
        new_train_arcs.extend(slot_arcs[need_val_arcs:])

    # Build opening + continuation records (no cross-slot transition, matching Rolling Pool runtime)
    new_train_rows = build_records_from_arcs(new_train_arcs, seed=args.seed, include_transitions=False)
    new_val_rows = build_records_from_arcs(new_val_arcs, seed=args.seed + 1, include_transitions=False)

    # Combine old + new and validate / deduplicate globally within each split
    combined_train_raw = train_old + new_train_rows
    train_report = validate_records(
        combined_train_raw,
        similarity_threshold=0.55,
        reject_fixed_time=True,
        reject_stale_prompt=True,
    )
    print(
        f"Combined train before balancing: {train_report.valid_rows}/{train_report.total_rows} "
        f"(rej_q={train_report.rejected_quality}, rej_dup={train_report.rejected_duplicate})"
    )

    combined_val_raw = val_old + new_val_rows
    val_report = validate_records(
        combined_val_raw,
        similarity_threshold=0.55,
        reject_fixed_time=True,
        reject_stale_prompt=True,
    )

    # Cross-split leakage removal: drop any val row with arc_id or near-dup >= 0.55 against train
    train_arc_ids = {_base_arc_id(r) for r in train_report.cleaned_records if _base_arc_id(r)}
    train_texts = [r["messages"][-1]["content"] for r in train_report.cleaned_records]
    train_texts_lower = {t.lower() for t in train_texts}

    clean_val_pool: list[dict[str, Any]] = []
    for rec in val_report.cleaned_records:
        aid = _base_arc_id(rec)
        if aid and aid in train_arc_ids:
            continue
        txt = rec["messages"][-1]["content"]
        if txt.lower() in train_texts_lower:
            continue
        if any(text_similarity(txt, tr) >= 0.55 for tr in train_texts):
            continue
        clean_val_pool.append(rec)

    # Balance exact counts per slot (keep ALL new diverse quotes first, then fill with migrated old quotes)
    def _select_balanced(rows: list[dict[str, Any]], target_per_slot: int) -> list[dict[str, Any]]:
        selected: list[dict[str, Any]] = []
        for slot in TIME_SLOTS:
            slot_rows = [r for r in rows if r["meta"]["time_slot"] == slot]
            new_rows = [r for r in slot_rows if "_v2_" in str(r["meta"].get("arc_id", ""))]
            old_rows = [r for r in slot_rows if "_v2_" not in str(r["meta"].get("arc_id", ""))]
            rng.shuffle(new_rows)
            rng.shuffle(old_rows)
            # Prioritize all new diverse quotes, then top up with migrated quotes
            picked = (new_rows + old_rows)[:target_per_slot]
            selected.extend(picked)
        rng.shuffle(selected)
        return selected

    final_train = _select_balanced(train_report.cleaned_records, args.train_per_slot)
    final_val = _select_balanced(clean_val_pool, args.val_per_slot)

    # Final strict validation pass on balanced outputs
    final_train_rep = validate_records(
        final_train, similarity_threshold=0.55, reject_fixed_time=True, reject_stale_prompt=True
    )
    final_val_rep = validate_records(
        final_val, similarity_threshold=0.55, reject_fixed_time=True, reject_stale_prompt=True
    )
    assert final_train_rep.valid_rows == len(final_train), "Final train failed strict validation"
    assert final_val_rep.valid_rows == len(final_val), "Final val failed strict validation"

    val_texts_lower = {r["messages"][-1]["content"].lower() for r in final_val}
    final_dpo = _build_upgraded_dpo(
        dpo_migrated=dpo_old,
        train_rows=final_train,
        val_texts_lower=val_texts_lower,
        target_per_slot=args.dpo_per_slot,
        seed=args.seed,
    )

    _write_jsonl(data_dir / "train_clean.jsonl", final_train)
    _write_jsonl(data_dir / "train.jsonl", final_train)
    _write_jsonl(data_dir / "val.jsonl", final_val)
    _write_jsonl(data_dir / "dpo.jsonl", final_dpo)

    # Cross-split leakage audit
    f_train_arcs = {_base_arc_id(r) for r in final_train if _base_arc_id(r)}
    f_val_arcs = {_base_arc_id(r) for r in final_val if _base_arc_id(r)}
    f_train_texts = [r["messages"][-1]["content"] for r in final_train]
    f_val_texts = [r["messages"][-1]["content"] for r in final_val]
    max_sim = max(
        (text_similarity(vt, tt) for vt in f_val_texts for tt in f_train_texts),
        default=0.0,
    )

    def _summarize_sft(rows: list[dict[str, Any]], rep: Any, name: str) -> dict[str, Any]:
        words = sorted(len(tokenize(r["messages"][-1]["content"])) for r in rows)
        return {
            "name": name,
            "count": len(rows),
            "slots": dict(Counter(r["meta"]["time_slot"] for r in rows)),
            "turns": dict(Counter(r["meta"]["turn_kind"] for r in rows)),
            "sentences_dist": {str(k): v for k, v in sorted(rep.sentence_counts.items())},
            "short_quotes_le_22w": rep.short_quote_count,
            "short_quotes_pct": round(rep.short_quote_count / max(1, len(rows)) * 100, 1),
            "words_min": words[0] if words else 0,
            "words_median": words[len(words) // 2] if words else 0,
            "words_max": words[-1] if words else 0,
            "rejected_fixed_time": rep.rejected_fixed_time,
            "rejected_stale_prompt": rep.rejected_stale_prompt,
        }

    summary = {
        "train": _summarize_sft(final_train, final_train_rep, "train_clean.jsonl"),
        "val": _summarize_sft(final_val, final_val_rep, "val.jsonl"),
        "leakage_check": {
            "shared_arc_ids": len(f_train_arcs & f_val_arcs),
            "exact_text_overlap": len(
                {t.lower() for t in f_train_texts} & {t.lower() for t in f_val_texts}
            ),
            "max_val_vs_train_similarity": round(max_sim, 4),
        },
        "dpo": {
            "count": len(final_dpo),
            "slots": dict(Counter(r["meta"]["time_slot"] for r in final_dpo)),
            "rejection_types": dict(
                Counter(r["meta"].get("rejection_type", "unknown") for r in final_dpo)
            ),
        },
    }
    (data_dir / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
