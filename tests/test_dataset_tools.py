"""Unit tests for dataset preparation and quality validation tooling."""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

from core.arc_engine import load_arcs
from training.benchmark_ab import build_benchmark_cases, render_blind_review
from training.build_onpolicy_dpo import assemble_onpolicy_dpo
from training.curate_sft_dataset import (
    compute_record_id,
    curate_sft_datasets,
)
from training.generate_onpolicy_prompts import build_onpolicy_prompts
from training.migrate_dataset import migrate_dpo_records, migrate_sft_records
from training.prepare_dataset import (
    build_dpo_seed,
    build_records_from_arcs,
    split_arcs_stratified,
    stratified_split,
)
from training.validate_dataset import validate_records


class TestDatasetTools(unittest.TestCase):
    def test_prepare_dataset_and_validate_seed(self) -> None:
        arcs = load_arcs()
        records = build_records_from_arcs(arcs, seed=7, include_transitions=True)
        expected_total = sum(len(a.beats) for a in arcs) + len(arcs)
        self.assertEqual(len(records), expected_total)

        train_rows, val_rows = stratified_split(records, val_ratio=0.1, seed=7)
        self.assertEqual(len(train_rows) + len(val_rows), len(records))
        self.assertGreaterEqual(len(val_rows), 5)

        # Ensure zero arc_id leakage between train and val splits
        train_arcs = {str(r["meta"]["arc_id"]).split("__to__")[-1] for r in train_rows}
        val_arcs = {str(r["meta"]["arc_id"]).split("__to__")[-1] for r in val_rows}
        self.assertFalse(train_arcs & val_arcs)

        report = validate_records(records)
        self.assertEqual(report.rejected_schema, 0)
        self.assertEqual(report.rejected_quality, 0)
        self.assertEqual(report.rejected_duplicate, 0)
        self.assertEqual(report.valid_rows, len(records))

        dpo_pairs = build_dpo_seed(train_rows, seed=7)
        self.assertEqual(len(dpo_pairs), len(train_rows))
        self.assertIn("chosen", dpo_pairs[0])
        self.assertIn("rejected", dpo_pairs[0])

    def test_split_arcs_first_has_zero_src_or_dst_leakage(self) -> None:
        arcs = load_arcs()
        train_arcs, val_arcs = split_arcs_stratified(arcs, val_ratio=0.1, seed=42)
        train_rows = build_records_from_arcs(train_arcs, seed=42, include_transitions=True)
        val_rows = build_records_from_arcs(val_arcs, seed=43, include_transitions=True)

        def _all_referenced_arc_ids(rows: list[dict]) -> set[str]:
            ids: set[str] = set()
            for r in rows:
                for part in str(r["meta"]["arc_id"]).split("__to__"):
                    ids.add(part)
            return ids

        self.assertFalse(_all_referenced_arc_ids(train_rows) & _all_referenced_arc_ids(val_rows))
        train_texts = {r["messages"][-1]["content"] for r in train_rows}
        val_texts = {r["messages"][-1]["content"] for r in val_rows}
        self.assertFalse(train_texts & val_texts)

    def test_validator_rejects_cliches_and_near_duplicates(self) -> None:
        sample = [
            {
                "messages": [
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "Khung giờ: Buổi sáng (morning)."},
                    {
                        "role": "assistant",
                        "content": "Mở mười bốn tab lúc sáng sớm là cách ta bày biện cho lương tâm yên lòng.",
                    },
                ],
                "meta": {"time_slot": "morning", "turn_kind": "opening"},
            },
            {
                "messages": [
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "Khung giờ: Buổi sáng (morning)."},
                    {
                        "role": "assistant",
                        "content": "Mở mười bốn tab lúc sáng sớm là cách ta bày biện cho lương tâm rất yên lòng.",
                    },
                ],
                "meta": {"time_slot": "morning", "turn_kind": "opening"},
            },
            {
                "messages": [
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "Khung giờ: Buổi sáng (morning)."},
                    {
                        "role": "assistant",
                        "content": "Cuộc sống là một hành trình dài nên hãy cố lên và đừng bỏ cuộc nhé.",
                    },
                ],
                "meta": {"time_slot": "morning", "turn_kind": "opening"},
            },
        ]
        report = validate_records(sample, similarity_threshold=0.55)
        self.assertEqual(report.valid_rows, 1)
        self.assertEqual(report.rejected_duplicate, 1)
        self.assertEqual(report.rejected_quality, 1)

    def test_validator_rejects_stale_prompts_and_fixed_times(self) -> None:
        sample = [
            {
                "messages": [
                    {"role": "system", "content": "sys"},
                    {
                        "role": "user",
                        "content": "Khung giờ: Buổi sáng (morning).\nNgày: Thứ Tư. Thời lượng ngồi máy: 90 phút.",
                    },
                    {
                        "role": "assistant",
                        "content": "Mở nhiều thẻ trình duyệt đầu ngày là cách ta tự tạo cảm giác rất bận rộn.",
                    },
                ],
                "meta": {"time_slot": "morning", "turn_kind": "opening"},
            },
            {
                "messages": [
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "Khung giờ: Đêm khuya (late_night)."},
                    {
                        "role": "assistant",
                        "content": "Tắt màn hình sớm là lời hứa đẹp nhất trước khi ta bấm xem thêm một tập nữa.",
                    },
                ],
                "meta": {"time_slot": "late_night", "turn_kind": "opening"},
            },
            {
                "messages": [
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "Khung giờ: Buổi sáng (morning)."},
                    {
                        "role": "assistant",
                        "content": "Đúng chín giờ sáng thứ Hai nào ta cũng vạch kế hoạch rực rỡ rồi để đó ngắm.",
                    },
                ],
                "meta": {"time_slot": "morning", "turn_kind": "opening"},
            },
            {
                "messages": [
                    {"role": "system", "content": "sys"},
                    {"role": "user", "content": "Khung giờ: Buổi tối (evening)."},
                    {
                        "role": "assistant",
                        "content": "Tối nay tự hứa ngủ sớm. Mười phút sau vẫn mở thêm hai bài đọc dở.",
                    },
                ],
                "meta": {"time_slot": "evening", "turn_kind": "opening"},
            },
        ]
        report = validate_records(sample)
        self.assertEqual(report.valid_rows, 1)
        self.assertEqual(report.rejected_stale_prompt, 2)
        self.assertEqual(report.rejected_fixed_time, 1)
        self.assertEqual(report.sentence_counts.get(2), 1)
        self.assertEqual(report.short_quote_count, 1)

    def test_migrate_legacy_records_drops_late_night_and_fixed_times(self) -> None:
        legacy = [
            {
                "messages": [
                    {"role": "system", "content": "old sys"},
                    {
                        "role": "user",
                        "content": (
                            "Khung giờ: Buổi tối (evening).\n"
                            "Giọng điệu bắt buộc: Giọng cũ.\n"
                            "Ngày: Thứ Tư. Thời lượng ngồi máy: 180 phút.\n"
                            "Các câu gần nhất (mới nhất ở cuối):\n"
                            "- Câu một cũ.\n"
                            "- Câu hai cũ không dính giờ.\n"
                            "Hãy viết câu tiếp theo nối mạch tự nhiên với dòng suy nghĩ trên."
                        ),
                    },
                    {
                        "role": "assistant",
                        "content": "Đặt điện thoại úp xuống bàn năm phút là cách nhanh nhất để chấm dứt ca làm thêm cho thuật toán.",
                    },
                ],
                "meta": {"time_slot": "evening", "turn_kind": "continuation", "arc_id": "e1"},
            },
            {
                "messages": [
                    {"role": "system", "content": "old sys"},
                    {"role": "user", "content": "Khung giờ: Đêm khuya (late_night).\nNgày: Thứ Hai."},
                    {
                        "role": "assistant",
                        "content": "Càng muộn đầu óc lại càng hăng hái suy nghĩ chuyện lớn lao thay vì đi ngủ.",
                    },
                ],
                "meta": {"time_slot": "late_night", "turn_kind": "opening", "arc_id": "ln1"},
            },
            {
                "messages": [
                    {"role": "system", "content": "old sys"},
                    {"role": "user", "content": "Khung giờ: Buổi sáng (morning).\nNgày: Thứ Hai."},
                    {
                        "role": "assistant",
                        "content": "Đúng chín giờ sáng thứ Hai ta mở hộp thư với khí thế cao ngút trời.",
                    },
                ],
                "meta": {"time_slot": "morning", "turn_kind": "opening", "arc_id": "m1"},
            },
        ]
        cleaned, stats = migrate_sft_records(legacy)
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(stats["dropped_invalid_slot"], 1)
        self.assertEqual(stats["dropped_fixed_time"], 1)
        user_turn = cleaned[0]["messages"][1]["content"]
        self.assertNotIn("Ngày:", user_turn)
        self.assertEqual(user_turn.count("\n- "), 1)
        self.assertIn("pha chút trầm lắng cuối ngày", user_turn)

        dpo_legacy = [
            {
                "prompt": legacy[0]["messages"][:2],
                "chosen": [legacy[0]["messages"][2]],
                "rejected": [{"role": "assistant", "content": "Hãy cố lên nhé!"}],
                "meta": legacy[0]["meta"],
            },
            {
                "prompt": legacy[1]["messages"][:2],
                "chosen": [legacy[1]["messages"][2]],
                "rejected": [{"role": "assistant", "content": "Hãy cố lên nhé!"}],
                "meta": legacy[1]["meta"],
            },
        ]
        dpo_clean, dpo_stats = migrate_dpo_records(dpo_legacy)
        self.assertEqual(len(dpo_clean), 1)
        self.assertEqual(dpo_stats["dropped_invalid_slot"], 1)

    def test_colab_notebook_is_valid_json(self) -> None:
        training_dir = Path(__file__).resolve().parent.parent / "training"
        for name in ("finetune_colab.ipynb", "colab_judge_curate.ipynb"):
            nb_path = training_dir / name
            nb = json.loads(nb_path.read_text(encoding="utf-8"))
            self.assertEqual(nb["nbformat"], 4)
            self.assertGreaterEqual(len(nb["cells"]), 6)
            for cell in nb["cells"]:
                if cell.get("cell_type") != "code":
                    continue
                src = "".join(
                    line for line in cell.get("source", []) if not line.lstrip().startswith("!")
                )
                ast.parse(src)

    def test_curate_sft_dataset_balances_slots_applies_topic_hint_and_judge_scores(self) -> None:
        arcs = load_arcs()
        train_arcs, val_arcs = split_arcs_stratified(arcs, val_ratio=0.15, seed=11)
        train_rows = build_records_from_arcs(train_arcs, seed=11, include_transitions=False)
        val_rows = build_records_from_arcs(val_arcs, seed=12, include_transitions=False)

        # Attach meta.topic to openings and simulate Colab judge scores
        judge_scores: dict[str, float] = {}
        for idx, rec in enumerate(train_rows):
            if rec["meta"]["turn_kind"] == "opening":
                rec["meta"]["topic"] = f"góc nhìn đời thường số {idx}"
            slot = rec["meta"]["time_slot"]
            text = rec["messages"][-1]["content"]
            judge_scores[compute_record_id(slot, text)] = 4.8 if idx % 2 == 0 else 2.5

        curated_train, curated_val, summary = curate_sft_datasets(
            train_rows,
            val_rows,
            target_per_slot=12,
            val_per_slot=4,
            max_motif_ratio=0.10,
            judge_scores=judge_scores,
            min_judge_score=4.0,
            topic_hint_ratio=0.70,
            seed=42,
        )
        self.assertGreater(len(curated_train), 20)
        self.assertEqual(summary["leakage_check"]["shared_arc_ids"], 0)
        self.assertEqual(summary["leakage_check"]["exact_text_overlap"], 0)
        self.assertTrue(summary["used_judge_scores"])
        self.assertGreater(summary["train"]["openings_with_topic_hint"], 0)
        hinted_users = [
            r["messages"][1]["content"]
            for r in curated_train
            if (r.get("meta") or {}).get("topic_hint_applied")
        ]
        self.assertTrue(
            all("lấy cảm hứng từ góc nhìn:" in u for u in hinted_users),
        )

    def test_generate_onpolicy_prompts_and_assemble_dpo(self) -> None:
        arcs = load_arcs()
        train_arcs, val_arcs = split_arcs_stratified(arcs, val_ratio=0.15, seed=5)
        train_rows = build_records_from_arcs(train_arcs, seed=5, include_transitions=False)
        val_rows = build_records_from_arcs(val_arcs, seed=6, include_transitions=False)

        prompts = build_onpolicy_prompts(train_rows, val_rows, per_slot=10, seed=42)
        self.assertEqual(len(prompts), 40)
        val_texts = {r["messages"][-1]["content"].lower() for r in val_rows}
        for p in prompts:
            if p["anchor_quote"]:
                self.assertNotIn(p["anchor_quote"].lower(), val_texts)
            self.assertEqual(len(p["messages"]), 2)

        # Build synthetic judged on-policy rows covering hard gate fail, soft win, and low-margin skip
        judged_rows = [
            {
                **prompts[0],
                "candidates": [
                    "Đúng chín giờ sáng thứ Hai nào ta cũng ngồi pha cà phê thật đậm.",
                    "Tiếng ấm nước sôi đầu ngày luôn tạo cảm giác hôm nay mình sống rất có quy củ.",
                ],
                "chosen": "Tiếng ấm nước sôi đầu ngày luôn tạo cảm giác hôm nay mình sống rất có quy củ.",
                "rejected": "Đúng chín giờ sáng thứ Hai nào ta cũng ngồi pha cà phê thật đậm.",
                "chosen_score": 4.5,
                "rejected_score": 2.0,
                "error_type": "fixed_time_leak",
            },
            {
                **prompts[1],
                "candidates": [
                    "Ngồi giữa phòng yên ắng mới thấy thời gian trôi chậm hơn hẳn mọi kế hoạch vội vã.",
                    "Chiến thắng lớn nhất cuối ngày là giữ trọn danh hiệu vô địch.",
                ],
                "chosen": "Ngồi giữa phòng yên ắng mới thấy thời gian trôi chậm hơn hẳn mọi kế hoạch vội vã.",
                "rejected": "Chiến thắng lớn nhất cuối ngày là giữ trọn danh hiệu vô địch.",
                "chosen_score": 4.5,
                "rejected_score": 2.5,
                "error_type": "flat_no_twist",
            },
            {
                **prompts[2],
                "candidates": [
                    "Buổi sáng nào mở cửa sổ ra cũng thấy cơn gió mát làm tỉnh cả đầu óc.",
                    "Buổi sáng mở cửa sổ ra đón gió mát giúp tinh thần đỡ lơ mơ hơn hẳn.",
                ],
                "chosen": "Buổi sáng nào mở cửa sổ ra cũng thấy cơn gió mát làm tỉnh cả đầu óc.",
                "rejected": "Buổi sáng mở cửa sổ ra đón gió mát giúp tinh thần đỡ lơ mơ hơn hẳn.",
                "chosen_score": 3.5,
                "rejected_score": 3.2,
                "error_type": "low_margin_should_skip",
            },
        ]
        safety_seed = build_dpo_seed(train_rows[:20], seed=9)
        pairs, summary = assemble_onpolicy_dpo(
            judged_rows,
            safety_seed,
            val_rows,
            target_total=12,
            safety_ratio=0.25,
            seed=42,
        )
        self.assertGreaterEqual(summary["filter_stats"]["accepted_onpolicy"], 2)
        self.assertEqual(summary["filter_stats"]["skipped_low_margin"], 1)
        self.assertGreaterEqual(len(pairs), 2)
        for pair in pairs:
            self.assertIn("prompt", pair)
            self.assertIn("chosen", pair)
            self.assertIn("rejected", pair)

    def test_benchmark_ab_case_builder_and_blind_review_renderer(self) -> None:
        cases = build_benchmark_cases(per_slot=4, seed=7)
        self.assertEqual(len(cases), 16)
        fake_eval_a = {
            "model_path": "a.gguf",
            "model_name": "a.gguf",
            "pass_at_1_pct": 87.5,
            "outputs": [
                {
                    "case_id": c["case_id"],
                    "time_slot": c["time_slot"],
                    "turn_kind": c["turn_kind"],
                    "topic_hint": c["topic_hint"],
                    "anchor_quote": c["anchor_quote"],
                    "text": f"Câu mẫu A cho {c['case_id']} đủ dài và gọn gàng.",
                    "passed": True,
                    "reasons": [],
                    "elapsed_s": 7.5,
                }
                for c in cases
            ],
        }
        fake_eval_b = {
            **fake_eval_a,
            "model_path": "b.gguf",
            "model_name": "b.gguf",
            "pass_at_1_pct": 93.8,
        }
        blind_md, key = render_blind_review(fake_eval_a, fake_eval_b, seed=7)
        self.assertIn("Blind A/B Review", blind_md)
        self.assertEqual(len(key["case_mapping"]), 16)
        self.assertNotIn("a.gguf", blind_md)
        self.assertNotIn("b.gguf", blind_md)


if __name__ == "__main__":
    unittest.main()
