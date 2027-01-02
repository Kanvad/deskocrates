#!/usr/bin/env python3
"""Run a local Blind A/B benchmark between two GGUF models using bin/llama-completion."""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import mean, median
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.context import SLOT_TOPIC_HINTS, TIME_SLOTS, build_context
from core.providers.base import ProviderError
from core.providers.llama_cpp import LlamaCppProvider
from core.quality_gate import QualityGate, tokenize

DEFAULT_CONTINUATION_ANCHORS: dict[str, tuple[str, ...]] = {
    "morning": (
        "Đèn xanh mới lóe chưa trọn nhịp mà còi sau lưng đã bấm rền vang. Ai ra đường đầu ngày cũng tin mình đang đi giải cứu thế giới.",
        "Chiếc ba lô đầu ngày nặng thêm nửa cân chỉ vì mang theo đủ thứ dự phòng cho những tình huống chẳng bao giờ xảy ra.",
        "Bàn làm việc vừa được lau sạch bóng như thể chỉ cần gọn gàng hơn một chút là mọi việc khó sẽ tự giải quyết.",
        "Ly nước ấm vừa rót ra bàn mà danh sách đầu việc đã kịp nở dài thêm ba gạch đầu dòng đầy khí thế.",
        "Tiếng bước chân ngoài hành lang vội vã đến mức người đi chậm bỗng thấy mình như đang sống ở múi giờ khác.",
    ),
    "noon": (
        "Bữa trưa vừa kết thúc là toàn bộ tham vọng đầu ngày đồng loạt chuyển sang trạng thái chờ duyệt.",
        "Cơn gió quạt quay đều giữa trưa có khả năng thuyết phục ta nghỉ ngơi hiệu quả hơn mọi lời khuyên sức khỏe.",
        "Cả nhóm họp bàn chọn món ăn trưa nghiêm túc như đang ký hiệp ước hòa bình rồi cuối cùng vẫn quay về quán cũ.",
        "Đọc đi đọc lại cùng một dòng chữ tới lần thứ ba mà vẫn thấy nội dung mới mẻ như lần đầu gặp mặt.",
        "Bóng nắng đứng thẳng ngoài sân khiến ngay cả tốc độ chớp mắt cũng tự giác chậm lại một nhịp.",
    ),
    "afternoon": (
        "Nắng xiên qua rèm cửa nhắc nhẹ rằng phần lớn sự kiên nhẫn của hôm nay đã được dùng hết từ nửa đầu ca.",
        "Sửa xong một lỗi nhỏ tưởng chừng vô nghĩa vào cuối chiều lại mang đến cảm giác nhẹ nhõm khó giải thích.",
        "Ngụm nước lọc mát cuối buổi chiều đôi khi kéo tinh thần tỉnh lại hiệu quả hơn mọi kế hoạch cải thiện năng suất.",
        "Đeo chiếc tai nghe lên mà không bật nhạc đôi khi chỉ là cách lịch sự để giữ một khoảng yên tĩnh cho riêng mình.",
        "Bầu trời ngoài ô kính ngả màu dịu mắt đúng lúc tinh thần vừa kịp thương lượng xong với những việc còn dang dở.",
    ),
    "evening": (
        "Thay bộ đồ mặc nhà rộng rãi vào là mọi sự nghiêm trọng của cả ngày tự động giảm xuống còn một nửa.",
        "Cuốn sách đặt ở đầu giường luôn hoàn thành xuất sắc nhiệm vụ ru ngủ ngay từ trang thứ hai.",
        "Chọn phim mất nửa tiếng chỉ để cuối cùng bật lại một tập cũ từng xem thuộc lòng cho đỡ phải suy nghĩ.",
        "Đặt điện thoại úp xuống bàn năm phút mới nhận ra căn phòng yên ắng hơn ta tưởng rất nhiều.",
        "Tối nay tự hứa sẽ ngủ thật sớm để ngày mai sống kỷ luật như một con người hoàn toàn mới.",
    ),
}


def build_benchmark_cases(per_slot: int = 10, seed: int = 42) -> list[dict[str, Any]]:
    """Build deterministic opening (with topic_hint) + continuation benchmark prompts."""
    rng = random.Random(seed)
    cases: list[dict[str, Any]] = []
    anchor_time = datetime(2027, 1, 2, 12, 0)

    for slot in TIME_SLOTS:
        n_open = per_slot // 2
        n_cont = per_slot - n_open

        hints = list(SLOT_TOPIC_HINTS[slot])
        rng.shuffle(hints)
        for i in range(n_open):
            hint = hints[i % len(hints)]
            cases.append(
                {
                    "case_id": f"{slot}_open_{i + 1}",
                    "time_slot": slot,
                    "turn_kind": "opening",
                    "topic_hint": hint,
                    "anchor_quote": None,
                    "context": build_context(
                        now=anchor_time,
                        recent_quotes=(),
                        time_slot=slot,
                        topic_hint=hint,
                    ),
                }
            )

        anchors = list(DEFAULT_CONTINUATION_ANCHORS[slot])
        rng.shuffle(anchors)
        for i in range(n_cont):
            anchor = anchors[i % len(anchors)]
            cases.append(
                {
                    "case_id": f"{slot}_cont_{i + 1}",
                    "time_slot": slot,
                    "turn_kind": "continuation",
                    "topic_hint": None,
                    "anchor_quote": anchor,
                    "context": build_context(
                        now=anchor_time,
                        recent_quotes=(anchor,),
                        time_slot=slot,
                    ),
                }
            )
    return cases


def evaluate_model(
    model_path: Path,
    cases: list[dict[str, Any]],
    *,
    binary_path: Path | None = None,
    threads: int = 0,
) -> dict[str, Any]:
    """Run all benchmark cases against a single GGUF model and gather quality/latency stats."""
    provider = LlamaCppProvider(
        model_path=str(model_path),
        binary_path=binary_path,
        threads=threads,
        use_prompt_cache=True,
    )
    gate = QualityGate(reject_fixed_time=True, motif_cooldown_window=0)

    outputs: list[dict[str, Any]] = []
    latencies: list[float] = []
    word_counts: list[int] = []
    fail_reasons: Counter[str] = Counter()
    passed_count = 0

    for case in cases:
        t0 = time.monotonic()
        error: str | None = None
        text = ""
        try:
            result = provider.generate(case["context"])
            text = result.text
        except ProviderError as exc:
            error = str(exc)
        elapsed = time.monotonic() - t0
        latencies.append(elapsed)

        recent = [case["anchor_quote"]] if case["anchor_quote"] else []
        if error:
            passed = False
            reasons = (f"provider_error:{error}",)
        else:
            verdict = gate.check(text, recent_quotes=recent)
            passed = verdict.passed
            reasons = verdict.reasons
            text = verdict.cleaned_text or text

        if passed:
            passed_count += 1
            word_counts.append(len(tokenize(text)))
        else:
            for r in reasons:
                fail_reasons[r.split(":", 1)[0]] += 1

        outputs.append(
            {
                "case_id": case["case_id"],
                "time_slot": case["time_slot"],
                "turn_kind": case["turn_kind"],
                "topic_hint": case["topic_hint"],
                "anchor_quote": case["anchor_quote"],
                "text": text,
                "passed": passed,
                "reasons": list(reasons),
                "elapsed_s": round(elapsed, 2),
            }
        )

    total = max(1, len(cases))
    return {
        "model_path": str(model_path),
        "model_name": model_path.name,
        "size_mb": round(model_path.stat().st_size / (1024 * 1024), 1) if model_path.is_file() else 0.0,
        "modern_flags_used": provider._use_modern_flags,
        "total_cases": len(cases),
        "pass_at_1": passed_count,
        "pass_at_1_pct": round(100.0 * passed_count / total, 1),
        "latency_mean_s": round(mean(latencies), 2) if latencies else 0.0,
        "latency_median_s": round(median(latencies), 2) if latencies else 0.0,
        "words_median": median(word_counts) if word_counts else 0,
        "short_quotes_le_22w_pct": round(
            100.0 * sum(1 for w in word_counts if w <= 22) / max(1, len(word_counts)),
            1,
        ),
        "fail_reasons": dict(fail_reasons),
        "outputs": outputs,
    }


def render_blind_review(
    eval_a: dict[str, Any],
    eval_b: dict[str, Any],
    *,
    seed: int = 42,
) -> tuple[str, dict[str, Any]]:
    """Randomize A/B per prompt into a blind Markdown review sheet plus answer key."""
    rng = random.Random(seed)
    lines = [
        "# Blind A/B Review — Deskocrates",
        "",
        "Chấm cảm quan từng cặp (`X` thắng / `Y` thắng / Hòa) rồi mở `answer_key.json` để đối chiếu.",
        "",
    ]
    mapping: list[dict[str, Any]] = []

    for idx, (row_a, row_b) in enumerate(zip(eval_a["outputs"], eval_b["outputs"]), start=1):
        swap = rng.choice((False, True))
        x_row, y_row = (row_b, row_a) if swap else (row_a, row_b)
        x_owner = "model_b" if swap else "model_a"
        y_owner = "model_a" if swap else "model_b"

        mapping.append(
            {
                "index": idx,
                "case_id": row_a["case_id"],
                "X": x_owner,
                "Y": y_owner,
            }
        )

        lines.append(f"## #{idx} — `{row_a['time_slot']}` ({row_a['turn_kind']})")
        if row_a["topic_hint"]:
            lines.append(f"- **Góc nhìn gợi ý:** {row_a['topic_hint']}")
        if row_a["anchor_quote"]:
            lines.append(f"- **Câu neo trước đó:** {row_a['anchor_quote']}")
        x_badge = "OK" if x_row["passed"] else f"FAIL: {', '.join(x_row['reasons'])}"
        y_badge = "OK" if y_row["passed"] else f"FAIL: {', '.join(y_row['reasons'])}"
        lines.append(f"- **Ứng viên X** `[{x_badge}]`: {x_row['text']}")
        lines.append(f"- **Ứng viên Y** `[{y_badge}]`: {y_row['text']}")
        lines.append("- **Bình chọn:** `[ ] X`  `[ ] Y`  `[ ] Hòa`")
        lines.append("")

    answer_key = {
        "model_a": {k: v for k, v in eval_a.items() if k != "outputs"},
        "model_b": {k: v for k, v in eval_b.items() if k != "outputs"},
        "case_mapping": mapping,
    }
    return "\n".join(lines), answer_key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Blind A/B benchmark for two Deskocrates GGUFs")
    parser.add_argument("--model-a", type=Path, required=True, help="Baseline GGUF (e.g. dist/deskocrates.gguf)")
    parser.add_argument("--model-b", type=Path, required=True, help="Candidate GGUF (e.g. deskocrates-q5_k_m.gguf)")
    parser.add_argument("--binary", type=Path, default=None, help="Optional explicit llama-completion path")
    parser.add_argument("--threads", type=int, default=0)
    parser.add_argument("--per-slot", type=int, default=10, help="Cases per time slot (default 10 => 40 total)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=PROJECT_ROOT / "training" / "output" / "ab_benchmark",
    )
    args = parser.parse_args(argv)

    cases = build_benchmark_cases(per_slot=args.per_slot, seed=args.seed)
    print(f"Benchmarking {len(cases)} cases on Model A: {args.model_a} ...")
    eval_a = evaluate_model(args.model_a, cases, binary_path=args.binary, threads=args.threads)
    print(f"Benchmarking {len(cases)} cases on Model B: {args.model_b} ...")
    eval_b = evaluate_model(args.model_b, cases, binary_path=args.binary, threads=args.threads)

    blind_md, answer_key = render_blind_review(eval_a, eval_b, seed=args.seed)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "blind_review.md").write_text(blind_md, encoding="utf-8")
    (args.out_dir / "answer_key.json").write_text(
        json.dumps(answer_key, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("\n=== TỔNG KẾT ĐỊNH LƯỢNG ===")
    print(json.dumps({"model_a": answer_key["model_a"], "model_b": answer_key["model_b"]}, ensure_ascii=False, indent=2))
    print(f"\nĐã xuất file chấm mù tại: {args.out_dir / 'blind_review.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
