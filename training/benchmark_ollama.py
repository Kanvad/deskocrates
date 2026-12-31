#!/usr/bin/env python3
"""A/B benchmark for Deskocrates Ollama models (speed, token/s, QualityGate pass rate, samples)."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.context import TIME_SLOTS, build_context
from core.providers.ollama import OllamaProvider
from core.quality_gate import QualityGate


@dataclass(frozen=True)
class BenchmarkCase:
    case_id: str
    time_slot: str
    turn_kind: str
    timestamp: datetime
    session_minutes: int
    recent_quotes: tuple[str, ...]


@dataclass
class CaseOutcome:
    case_id: str
    time_slot: str
    turn_kind: str
    wall_seconds: float
    load_seconds: float
    prompt_eval_seconds: float
    eval_seconds: float
    prompt_tokens: int
    eval_tokens: int
    tokens_per_second: float
    passed_quality_gate: bool
    quality_reasons: list[str]
    text: str
    error: str | None = None


# Fixed representative timestamps & recent quotes (4 cases x 5 time slots = 20 cases)
_SLOT_HOURS: dict[str, int] = {
    "morning": 9,
    "noon": 12,
    "afternoon": 15,
    "evening": 20,
    "late_night": 1,
}

_SLOT_PRIOR_QUOTES: dict[str, tuple[str, str, str]] = {
    "morning": (
        "Mở mười bốn tab lúc chín giờ sáng là nghi thức tạo cảm giác bận rộn trước khi thật sự làm việc.",
        "Ly cà phê đầu ngày thường không giải quyết được vấn đề, nhưng giúp ta lo lắng với tốc độ chuyên nghiệp hơn.",
        "Bản kế hoạch buổi sáng nào cũng viết bằng nét chữ của một người tin mình có bốn mươi tám tiếng mỗi ngày.",
    ),
    "noon": (
        "Mười hai giờ trưa là lúc trọng lực ở khu vực bàn làm việc bỗng tăng gấp đôi so với phần còn lại của Trái Đất.",
        "Sau bữa trưa, não người bước vào chế độ triết học nguyên thủy: nhìn con trỏ chuột và tự hỏi mình là ai.",
        "Cuộc họp lúc một giờ chiều là bài kiểm tra nghệ thuật gật đầu đúng nhịp khi tâm trí đã tạm đăng xuất.",
    ),
    "afternoon": (
        "Ba giờ chiều là lúc đầu óc chạy chế độ tiết kiệm điện nhưng tay vẫn giả vờ gõ phím rất đều.",
        "Chiếc ghế xoay buổi chiều không chỉ nâng đỡ cột sống mà còn giữ lại chút thể diện cuối cùng của sự tỉnh táo.",
        "Từ bốn giờ trở đi, mỗi lần liếc đồng hồ đều giống một vòng đàm phán ngoại giao đầy kiên nhẫn.",
    ),
    "evening": (
        "Tám giờ tối là khoảnh khắc ta trịnh trọng tuyên bố sẽ nghỉ ngơi rồi lướt màn hình thêm hai tiếng nữa.",
        "Nghịch lý của buổi tối là cả ngày mong được rảnh, đến lúc rảnh lại thấy áy náy vì mình đang ngồi yên.",
        "Lời hứa đi ngủ sớm lúc chín giờ tối luôn có độ tin cậy ngang bằng nút nhắc lại sau năm phút.",
    ),
    "late_night": (
        "Một giờ sáng là giờ hoàng đạo để bộ não nảy ra những kế hoạch đổi đời mà bảy giờ sáng sẽ giả vờ quên mất.",
        "Đêm khuya khiến mọi chuyện nhỏ bé bỗng mang dáng dấp bản thể học, nhất là câu hỏi có nên pha gói mì hay không.",
        "Tắt đèn đi ngủ là quyết định dũng cảm nhất trong ngày, vì nó buộc ta thừa nhận hôm nay chỉ làm được chừng này thôi.",
    ),
}

_PREV_SLOT: dict[str, str] = {
    "morning": "late_night",
    "noon": "morning",
    "afternoon": "noon",
    "evening": "afternoon",
    "late_night": "evening",
}


def build_benchmark_cases() -> list[BenchmarkCase]:
    """Build 20 deterministic prompts (4 per time slot: opening, 1-prev, 3-prev, transition)."""
    cases: list[BenchmarkCase] = []
    # 2026-12-30 is Wednesday
    base_day = datetime(2026, 12, 30, 0, 0)
    for slot_idx, slot in enumerate(TIME_SLOTS):
        hour = _SLOT_HOURS[slot]
        priors = _SLOT_PRIOR_QUOTES[slot]
        prev_slot_quote = _SLOT_PRIOR_QUOTES[_PREV_SLOT[slot]][-1]

        ts_base = base_day + timedelta(days=slot_idx % 5, hours=hour, minutes=15)
        cases.extend(
            [
                BenchmarkCase(
                    case_id=f"{slot}_opening",
                    time_slot=slot,
                    turn_kind="opening",
                    timestamp=ts_base,
                    session_minutes=20,
                    recent_quotes=(),
                ),
                BenchmarkCase(
                    case_id=f"{slot}_cont_1",
                    time_slot=slot,
                    turn_kind="continuation",
                    timestamp=ts_base + timedelta(minutes=25),
                    session_minutes=75,
                    recent_quotes=(priors[0],),
                ),
                BenchmarkCase(
                    case_id=f"{slot}_cont_3",
                    time_slot=slot,
                    turn_kind="continuation",
                    timestamp=ts_base + timedelta(minutes=50),
                    session_minutes=150,
                    recent_quotes=(priors[2], priors[1], priors[0]),
                ),
                BenchmarkCase(
                    case_id=f"{slot}_transition",
                    time_slot=slot,
                    turn_kind="transition",
                    timestamp=ts_base + timedelta(minutes=5),
                    session_minutes=180,
                    recent_quotes=(prev_slot_quote,),
                ),
            ]
        )
    return cases


def _post_json(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def unload_model(base_url: str, model: str, timeout: float = 15.0) -> None:
    """Ask Ollama to unload the model from RAM so cold-start timing is clean."""
    url = f"{base_url.rstrip('/')}/api/chat"
    try:
        _post_json(url, {"model": model, "messages": [], "keep_alive": 0}, timeout=timeout)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        pass


def benchmark_model(
    model: str,
    cases: list[BenchmarkCase],
    base_url: str,
    keep_alive: str,
    timeout: float,
    verbose: bool = True,
) -> dict[str, Any]:
    """Run all benchmark cases against a single Ollama model and return metrics + outcomes."""
    provider = OllamaProvider(
        base_url=base_url,
        model=model,
        keep_alive=keep_alive,
        timeout_seconds=timeout,
    )
    gate = QualityGate()
    chat_url = f"{base_url.rstrip('/')}/api/chat"

    unload_model(base_url, model)
    time.sleep(0.5)

    outcomes: list[CaseOutcome] = []
    generated_so_far: list[str] = []

    if verbose:
        print(f"\n=== Benchmark model: {model} ({len(cases)} prompts) ===")

    for idx, case in enumerate(cases, start=1):
        session_start = case.timestamp - timedelta(minutes=case.session_minutes)
        ctx = build_context(
            now=case.timestamp,
            session_start=session_start,
            today_count=idx,
            recent_quotes=list(case.recent_quotes),
        )
        payload = provider.build_payload(ctx)

        t0 = time.perf_counter()
        try:
            data = _post_json(chat_url, payload, timeout=timeout)
            wall = time.perf_counter() - t0
            raw_text = str(data.get("message", {}).get("content", "")).strip()
            load_s = float(data.get("load_duration", 0)) / 1e9
            prompt_s = float(data.get("prompt_eval_duration", 0)) / 1e9
            eval_s = float(data.get("eval_duration", 0)) / 1e9
            prompt_toks = int(data.get("prompt_eval_count", 0))
            eval_toks = int(data.get("eval_count", 0))
            tps = (eval_toks / eval_s) if eval_s > 0 else 0.0

            check_against = list(case.recent_quotes) + generated_so_far
            verdict = gate.check(raw_text, recent_quotes=check_against)
            if verdict.passed:
                generated_so_far.append(verdict.cleaned_text)

            outcome = CaseOutcome(
                case_id=case.case_id,
                time_slot=case.time_slot,
                turn_kind=case.turn_kind,
                wall_seconds=wall,
                load_seconds=load_s,
                prompt_eval_seconds=prompt_s,
                eval_seconds=eval_s,
                prompt_tokens=prompt_toks,
                eval_tokens=eval_toks,
                tokens_per_second=tps,
                passed_quality_gate=verdict.passed,
                quality_reasons=list(verdict.reasons),
                text=verdict.cleaned_text or raw_text,
            )
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            wall = time.perf_counter() - t0
            outcome = CaseOutcome(
                case_id=case.case_id,
                time_slot=case.time_slot,
                turn_kind=case.turn_kind,
                wall_seconds=wall,
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                prompt_tokens=0,
                eval_tokens=0,
                tokens_per_second=0.0,
                passed_quality_gate=False,
                quality_reasons=["request_error"],
                text="",
                error=str(exc),
            )

        outcomes.append(outcome)
        if verbose:
            tag = "PASS" if outcome.passed_quality_gate else f"FAIL({','.join(outcome.quality_reasons)})"
            cold_mark = " [COLD]" if idx == 1 else ""
            if outcome.error:
                print(f"[{idx:02d}/{len(cases)}] {case.case_id:22s}{cold_mark} {outcome.wall_seconds:5.2f}s | ERROR: {outcome.error}")
            else:
                print(
                    f"[{idx:02d}/{len(cases)}] {case.case_id:22s}{cold_mark} "
                    f"{outcome.wall_seconds:5.2f}s ({outcome.tokens_per_second:5.1f} tok/s) | {tag}"
                )
                print(f"    -> {outcome.text}")

    # Free RAM cleanly before next model
    unload_model(base_url, model)

    ok_outcomes = [o for o in outcomes if o.error is None]
    warm_outcomes = ok_outcomes[1:] if len(ok_outcomes) > 1 else ok_outcomes
    warm_walls = [o.wall_seconds for o in warm_outcomes]
    tps_list = [o.tokens_per_second for o in ok_outcomes if o.tokens_per_second > 0]
    pass_count = sum(1 for o in outcomes if o.passed_quality_gate)
    pass_rate = (pass_count / len(outcomes) * 100.0) if outcomes else 0.0

    summary = {
        "model": model,
        "total_cases": len(outcomes),
        "errors": sum(1 for o in outcomes if o.error is not None),
        "cold_wall_seconds": round(outcomes[0].wall_seconds, 3) if outcomes else 0.0,
        "cold_load_seconds": round(outcomes[0].load_seconds, 3) if outcomes else 0.0,
        "warm_avg_seconds": round(statistics.mean(warm_walls), 3) if warm_walls else 0.0,
        "warm_median_seconds": round(statistics.median(warm_walls), 3) if warm_walls else 0.0,
        "warm_max_seconds": round(max(warm_walls), 3) if warm_walls else 0.0,
        "avg_tokens_per_second": round(statistics.mean(tps_list), 2) if tps_list else 0.0,
        "quality_gate_pass_count": pass_count,
        "quality_gate_pass_rate_pct": round(pass_rate, 1),
    }
    return {"summary": summary, "outcomes": [asdict(o) for o in outcomes]}


def print_comparison_table(results: list[dict[str, Any]]) -> None:
    print("\n" + "=" * 96)
    print("TONG KET SO SANH A/B")
    print("=" * 96)
    header = (
        f"{'Model':22s} | {'Cold (s)':>8s} | {'Warm Avg':>8s} | {'Warm Med':>8s} | "
        f"{'Tok/s':>7s} | {'QG Pass':>12s} | {'Go/No-Go':>10s}"
    )
    print(header)
    print("-" * len(header))
    for item in results:
        s = item["summary"]
        go = (
            s["errors"] == 0
            and s["warm_avg_seconds"] <= 3.0
            and s["quality_gate_pass_rate_pct"] >= 85.0
        )
        verdict = "DAT" if go else "CAN XEM"
        qg_str = f"{s['quality_gate_pass_count']}/{s['total_cases']} ({s['quality_gate_pass_rate_pct']:4.1f}%)"
        print(
            f"{s['model']:22s} | {s['cold_wall_seconds']:8.2f} | {s['warm_avg_seconds']:8.2f} | "
            f"{s['warm_median_seconds']:8.2f} | {s['avg_tokens_per_second']:7.1f} | "
            f"{qg_str:>12s} | {verdict:>10s}"
        )
    print("=" * 96)
    print("Tieu chi Go/No-Go: Warm Avg <= 3.00s va QualityGate Pass lan 1 >= 85.0% (0 loi ket noi).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark so sanh toc do va chat luong QualityGate giua cac model Ollama cua Deskocrates."
    )
    parser.add_argument(
        "--models",
        nargs="+",
        default=["deskocrates", "deskocrates-05b"],
        help="Danh sach ten model trong Ollama can so sanh (mac dinh: deskocrates deskocrates-05b).",
    )
    parser.add_argument("--url", default="http://127.0.0.1:11434", help="URL server Ollama.")
    parser.add_argument("--keep-alive", default="2m", help="keep_alive trong luc chay benchmark.")
    parser.add_argument("--timeout", type=float, default=60.0, help="Timeout moi request (giay).")
    parser.add_argument("--limit", type=int, default=0, help="Gioi han so prompt (0 = du 20 prompt).")
    parser.add_argument("--json-out", type=Path, default=None, help="Ghi ket qua chi tiet ra file JSON.")
    args = parser.parse_args(argv)

    cases = build_benchmark_cases()
    if args.limit > 0:
        cases = cases[: args.limit]

    results: list[dict[str, Any]] = []
    for model in args.models:
        results.append(
            benchmark_model(
                model=model,
                cases=cases,
                base_url=args.url,
                keep_alive=args.keep_alive,
                timeout=args.timeout,
                verbose=True,
            )
        )

    print_comparison_table(results)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"Da luu bao cao JSON tai: {args.json_out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
