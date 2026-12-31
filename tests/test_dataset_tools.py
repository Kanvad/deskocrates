"""Unit tests for dataset preparation and quality validation tooling."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from core.arc_engine import load_arcs
from training.benchmark_ollama import build_benchmark_cases
from training.prepare_dataset import build_dpo_seed, build_records_from_arcs, stratified_split
from training.validate_dataset import validate_records


class TestDatasetTools(unittest.TestCase):
    def test_prepare_dataset_and_validate_seed(self) -> None:
        arcs = load_arcs()
        records = build_records_from_arcs(arcs, seed=7, include_transitions=True)
        # 25 arcs * 4 beats + 25 cross-slot transitions = 125 records
        self.assertEqual(len(records), 125)

        train_rows, val_rows = stratified_split(records, val_ratio=0.1, seed=7)
        self.assertEqual(len(train_rows) + len(val_rows), len(records))
        self.assertGreaterEqual(len(val_rows), 5)

        report = validate_records(records)
        self.assertEqual(report.rejected_schema, 0)
        self.assertEqual(report.rejected_quality, 0)
        self.assertEqual(report.rejected_duplicate, 0)
        self.assertEqual(report.valid_rows, len(records))

        dpo_pairs = build_dpo_seed(train_rows, seed=7)
        self.assertEqual(len(dpo_pairs), len(train_rows))
        self.assertIn("chosen", dpo_pairs[0])
        self.assertIn("rejected", dpo_pairs[0])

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

    def test_colab_notebook_is_valid_json(self) -> None:
        nb_path = Path(__file__).resolve().parent.parent / "training" / "finetune_colab.ipynb"
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        self.assertGreaterEqual(len(nb["cells"]), 8)

    def test_qwen05b_colab_notebook_and_modelfile(self) -> None:
        training_dir = Path(__file__).resolve().parent.parent / "training"
        nb_path = training_dir / "finetune_qwen05b_colab.ipynb"
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        self.assertGreaterEqual(len(nb["cells"]), 9)
        joined = "\n".join("".join(cell.get("source", [])) for cell in nb["cells"])
        self.assertIn("unsloth/Qwen2.5-0.5B-Instruct", joined)
        self.assertIn("FULL_FINETUNING_SFT = True", joined)
        self.assertIn("RUN_DPO = True", joined)
        self.assertIn('GGUF_QUANT = "q8_0"', joined)

        modelfile_text = (training_dir / "Modelfile.qwen05b").read_text(encoding="utf-8")
        self.assertIn("FROM ./deskocrates-05b-q8_0.gguf", modelfile_text)
        self.assertIn("PARAMETER num_ctx 512", modelfile_text)
        self.assertIn("PARAMETER num_predict 72", modelfile_text)
        self.assertIn('PARAMETER stop "\\n"', modelfile_text)

    def test_benchmark_suite_covers_all_time_slots(self) -> None:
        cases = build_benchmark_cases()
        self.assertEqual(len(cases), 20)
        slots = {c.time_slot for c in cases}
        self.assertEqual(slots, {"morning", "noon", "afternoon", "evening", "late_night"})
        kinds = {c.turn_kind for c in cases}
        self.assertEqual(kinds, {"opening", "continuation", "transition"})


if __name__ == "__main__":
    unittest.main()
