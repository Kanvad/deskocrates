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
        prev = "Giữa buổi chiều là minh chứng rõ nhất cho việc thời gian vừa trôi quá nhanh vừa trôi quá chậm."
        cand = "Giữa buổi chiều là minh chứng rõ nhất cho việc thời gian vừa trôi quá nhanh lại vừa trôi quá chậm."
        verdict = self.gate.check(cand, recent_quotes=[prev])
        self.assertFalse(verdict.passed)
        self.assertTrue(any(r.startswith("too_similar:") for r in verdict.reasons))

    def test_clean_quote_strips_prefix_and_quotes(self) -> None:
        raw = 'Câu triết lý: "Mở nhiều tab chỉ để chứng minh mình rất bận với chính mình."\nGiải thích thêm.'
        self.assertEqual(
            clean_quote_text(raw),
            "Mở nhiều tab chỉ để chứng minh mình rất bận với chính mình.",
        )

    def test_clean_quote_skips_preamble_lines(self) -> None:
        raw = (
            "Dưới đây là một câu triết lý dành cho bạn:\n"
            "Chiều xuống là lúc não tự động chuyển sang chế độ tiết kiệm điện."
        )
        self.assertEqual(
            clean_quote_text(raw),
            "Chiều xuống là lúc não tự động chuyển sang chế độ tiết kiệm điện.",
        )

    def test_rejects_incomplete_sentence(self) -> None:
        verdict = self.gate.check("Buổi sáng uống cà phê xong mới nhớ ra chưa mở máy tính để làm")
        self.assertFalse(verdict.passed)
        self.assertIn("incomplete_sentence", verdict.reasons)

    def test_rejects_english_and_foreign_scripts(self) -> None:
        eng = self.gate.check("Sometimes doing nothing is the smartest move you can make today.")
        self.assertFalse(eng.passed)
        self.assertIn("not_vietnamese", eng.reasons)

        mixed = self.gate.check(
            "Sometimes life is just endless boring meetings and một ly cà phê."
        )
        self.assertFalse(mixed.passed)
        self.assertIn("not_vietnamese", mixed.reasons)

        cjk = self.gate.check("Buổi sáng tỉnh dậy nhìn thấy chữ 你好 trên màn hình thật kỳ lạ.")
        self.assertFalse(cjk.passed)
        self.assertIn("foreign_script", cjk.reasons)

    def test_rejects_repeated_word_run(self) -> None:
        verdict = self.gate.check(
            "Buổi chiều buồn ngủ quá quá quá đến mức nhìn con trỏ cũng thấy êm."
        )
        self.assertFalse(verdict.passed)
        self.assertIn("repeated_words", verdict.reasons)

    def test_rejects_extended_emoji_blocks(self) -> None:
        for ch in ("\u2b50", "\u231a", "\U0001f004", "\u200d"):
            verdict = self.gate.check(
                f"Chiều muộn rồi vẫn ngồi đếm từng phút trôi qua thật chậm {ch}."
            )
            self.assertFalse(verdict.passed, f"Failed to reject {ch!r}")
            self.assertIn("contains_emoji", verdict.reasons)

    def test_rejects_hardcoded_weekdays_and_clock_times(self) -> None:
        weekday_cases = (
            "Sáng thứ Hai nào ta cũng tô màu lịch tuần rực rỡ rồi để đó nhìn cho đẹp.",
            "Tắt báo thức vào tối thứ Sáu mang lại cảm giác tự do khó tả vô cùng.",
            "Chủ Nhật là ngày ta hứa sẽ nghỉ ngơi nhưng vẫn mở máy xem danh sách việc.",
            "Họp buổi sáng thứ 4 thường dài hơn lượng cà phê còn lại trong chiếc cốc.",
        )
        for text in weekday_cases:
            verdict = self.gate.check(text)
            self.assertFalse(verdict.passed, f"Expected weekday rejection: {text}")
            self.assertTrue(
                any(r.startswith("fixed_weekday:") for r in verdict.reasons),
                verdict.reasons,
            )

        clock_cases = (
            "Viết danh sách đầu việc lúc chín giờ sáng là một thể loại văn học viễn tưởng.",
            "Đúng 14:30 mí mắt bắt đầu chịu sức hút lớn hơn mọi lời hứa kỷ luật.",
            "Tới 9h30 mà cốc cà phê đầu ngày vẫn chưa giúp bộ não chịu khởi động.",
            "Cả buổi sáng tỉnh táo nhưng đến mười một rưỡi câu hỏi ăn gì làm treo hệ thống.",
            "Thông báo họp đột xuất lúc bốn giờ rưỡi biến buổi chiều thành bài kiểm tra nhẫn nại.",
        )
        for text in clock_cases:
            verdict = self.gate.check(text)
            self.assertFalse(verdict.passed, f"Expected clock rejection: {text}")
            self.assertTrue(
                any(r.startswith("fixed_clock_time:") for r in verdict.reasons),
                verdict.reasons,
            )

    def test_allows_vietnamese_ordinals_and_durations(self) -> None:
        valid_cases = (
            "Bộ não cần năng lượng để làm việc nên lại tiêu thêm sức đi pha ly cà phê thứ hai.",
            "Đọc tới trang thứ tư thì dòng chữ bắt đầu trôi chậm hơn cả tốc độ chớp mắt.",
            "Ngồi nhìn con trỏ nhấp nháy suốt hai giờ giúp ta hiểu sâu sắc hơn về sự tĩnh lặng.",
            "Mất hơn một giờ để sắp xếp danh sách việc cần làm rồi ta thấy mình xứng đáng được nghỉ.",
            "Sửa lại bản nháp lần thứ năm mới nhận ra câu đầu tiên viết vội lại là câu ổn nhất.",
        )
        for text in valid_cases:
            verdict = self.gate.check(text)
            self.assertTrue(verdict.passed, f"False positive on {text!r}: {verdict.reasons}")


if __name__ == "__main__":
    unittest.main()
