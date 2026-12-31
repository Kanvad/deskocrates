"""Unit tests for the anti-cliché, anti-emoji, and deduplication QualityGate."""

from __future__ import annotations

import unittest

from core.quality_gate import QualityGate, clean_quote_text


class TestQualityGate(unittest.TestCase):
    def setUp(self) -> None:
        self.gate = QualityGate()

    def test_accepts_good_vietnamese_quote(self) -> None:
        text = "Mở mười bốn tab buổi sáng không hẳn là đa nhiệm, đôi khi đó chỉ là cách ta bày biện cho lương tâm yên lòng."
        verdict = self.gate.check(text)
        self.assertTrue(verdict.passed, verdict.reasons)

    def test_rejects_cliche(self) -> None:
        text = "Cuộc sống là một hành trình dài nên hãy cố lên và đừng bỏ cuộc dù gặp bất kỳ khó khăn nào."
        verdict = self.gate.check(text)
        self.assertFalse(verdict.passed)
        self.assertTrue(any(r.startswith("cliche:") for r in verdict.reasons))

    def test_rejects_emoji(self) -> None:
        text = "Buổi chiều uống một ngụm nước mát giúp đầu óc đỡ chạy chế độ tiết kiệm điện hơn hẳn ☕."
        verdict = self.gate.check(text)
        self.assertFalse(verdict.passed)
        self.assertIn("contains_emoji", verdict.reasons)

    def test_rejects_short_and_long_quotes(self) -> None:
        self.assertFalse(self.gate.check("Ngủ trưa ngon quá.").passed)
        too_long = " ".join(["từ"] * 50)
        self.assertFalse(self.gate.check(too_long).passed)

    def test_rejects_near_duplicate(self) -> None:
        prev = "Ba giờ chiều là minh chứng rõ nhất cho việc thời gian vừa trôi quá nhanh vừa trôi quá chậm."
        cand = "Ba giờ chiều là minh chứng rõ nhất cho việc thời gian vừa trôi quá nhanh lại vừa trôi quá chậm."
        verdict = self.gate.check(cand, recent_quotes=[prev])
        self.assertFalse(verdict.passed)
        self.assertTrue(any(r.startswith("too_similar:") for r in verdict.reasons))

    def test_clean_quote_strips_prefix_and_quotes(self) -> None:
        raw = 'Câu triết lý: "Mở nhiều tab chỉ để chứng minh mình rất bận với chính mình."\nGiải thích thêm.'
        self.assertEqual(
            clean_quote_text(raw),
            "Mở nhiều tab chỉ để chứng minh mình rất bận với chính mình.",
        )


if __name__ == "__main__":
    unittest.main()
