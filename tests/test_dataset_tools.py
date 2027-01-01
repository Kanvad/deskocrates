"""Unit tests for dataset preparation and quality validation tooling."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from core.arc_engine import load_arcs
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
        nb_path = Path(__file__).resolve().parent.parent / "training" / "finetune_colab.ipynb"
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        self.assertGreaterEqual(len(nb["cells"]), 8)


if __name__ == "__main__":
    unittest.main()
