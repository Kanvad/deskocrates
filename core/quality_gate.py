"""Quality Gate: filters clichés, emojis, bad lengths, and near-duplicate quotes."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence


CLICHE_PATTERNS: tuple[str, ...] = (
    "hãy cố lên",
    "đừng bỏ cuộc",
    "đừng bao giờ bỏ cuộc",
    "thất bại là mẹ thành công",
    "mỗi ngày là một cơ hội",
    "hãy tin vào bản thân",
    "cuộc sống là một hành trình",
    "hành trình vạn dặm",
    "không gì là không thể",
    "cứ đi rồi sẽ đến",
    "mọi chuyện rồi sẽ ổn",
    "sau cơn mưa trời lại sáng",
    "hãy sống trọn từng khoảnh khắc",
    "thành công không đến dễ dàng",
    "ước mơ không tự thành hiện thực",
    "nỗ lực sẽ được đền đáp",
    "đừng để ngày mai",
    "bạn xứng đáng với",
    "tỏa sáng theo cách của bạn",
    "yêu thương bản thân",
)

# Covers common Unicode emoji, pictograph, symbol, and ZWJ sequences
_EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001F2FF"
    "\U0001F300-\U0001FAFF"
    "\U00002300-\U000023FF"
    "\U00002600-\U000027BF"
    "\U00002B50"
    "\U0000200D"
    "\U0000FE0F"
    "]+",
    flags=re.UNICODE,
)

_PREFIX_RE = re.compile(
    r"^(?:câu\s*(?:triết\s*lý|nói)?\s*[:\-–—]|triết\s*lý\s*[:\-–—]|[-*•]\s*)",
    flags=re.IGNORECASE,
)

_PREAMBLE_LINE_RE = re.compile(
    r"^(?:"
    r"dưới\s+đây\s+là|"
    r"chắc\s+chắn\s+rồi|"
    r"tất\s+nhiên\s+rồi|"
    r"đây\s+là\s+(?:một\s+)?câu|"
    r"xin\s+gửi|"
    r"vâng\s*[:\-–—]|"
    r"ok\s*[:\-–—]|"
    r"here(?:'s| is)|"
    r"sure[,!:]|"
    r"certainly[,!:]|"
    r"(?:câu\s*(?:triết\s*lý|nói)?|triết\s*lý)\s*[:\-–—]\s*$"
    r")",
    flags=re.IGNORECASE,
)

_FOREIGN_SCRIPT_RE = re.compile(
    "["
    "\u0400-\u04FF"  # Cyrillic
    "\u3040-\u30FF"  # Hiragana / Katakana
    "\u3400-\u4DBF"  # CJK Extension A
    "\u4E00-\u9FFF"  # CJK Unified Ideographs
    "\uAC00-\uD7AF"  # Hangul
    "]",
    flags=re.UNICODE,
)

_VI_DIACRITIC_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯ"
    r"àáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệ"
    r"ìíỉĩịòóỏõọồốổỗộờớởỡợ"
    r"ùúủũụừứửữựỳýỷỹỵ"
    r"ÀÁẢÃẠẰẮẲẴẶẦẤẨẪẬÈÉẺẼẸỀẾỂỄỆ"
    r"ÌÍỈĨỊÒÓỎÕỌỒỐỔỖỘỜỚỞỠỢ"
    r"ÙÚỦŨỤỪỨỬỮỰỲÝỶỸỴ]",
)

_VALID_ENDINGS = (".", "!", "?", "…")

_WORD_RE = re.compile(r"[^\W\d_]+|\d+", flags=re.UNICODE)


@dataclass(frozen=True)
class QualityCheckResult:
    passed: bool
    reasons: tuple[str, ...]
    cleaned_text: str


def _vietnamese_word_ratio(tokens: Sequence[str]) -> float:
    """Return fraction of alphabetic tokens that contain Vietnamese diacritics."""
    alpha_tokens = [tok for tok in tokens if any(ch.isalpha() for ch in tok)]
    if not alpha_tokens:
        return 0.0
    vi_tokens = sum(1 for tok in alpha_tokens if _VI_DIACRITIC_RE.search(tok))
    return vi_tokens / len(alpha_tokens)


def _has_repeated_word_run(tokens: Sequence[str], min_run: int = 3) -> bool:
    """Return True if the same token repeats consecutively >= min_run times."""
    if len(tokens) < min_run:
        return False
    run = 1
    for i in range(1, len(tokens)):
        if tokens[i] == tokens[i - 1]:
            run += 1
            if run >= min_run:
                return True
        else:
            run = 1
    return False


def clean_quote_text(raw: str) -> str:
    """Strip wrappers, markdown formatting, preamble lines, and extraneous whitespace."""
    text = raw.strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines:
        selected: str | None = None
        for line in lines:
            stripped = _PREFIX_RE.sub("", line).strip().strip('"\'“”‘’`* ')
            if not stripped:
                continue
            if _PREAMBLE_LINE_RE.search(line):
                continue
            selected = stripped
            break
        text = selected if selected is not None else lines[0]
    text = _PREFIX_RE.sub("", text).strip()
    text = text.strip('"\'“”‘’`* ')
    text = re.sub(r"\s+", " ", text).strip()
    return text


def tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _WORD_RE.findall(text)]


def ngram_set(tokens: Sequence[str], n: int = 2) -> set[tuple[str, ...]]:
    if len(tokens) < n:
        return {tuple(tokens)} if tokens else set()
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def text_similarity(a: str, b: str) -> float:
    """Hybrid unigram + bigram Jaccard similarity in [0.0, 1.0]."""
    toks_a = tokenize(a)
    toks_b = tokenize(b)
    if not toks_a or not toks_b:
        return 0.0

    set_a1, set_b1 = set(toks_a), set(toks_b)
    uni = len(set_a1 & set_b1) / max(1, len(set_a1 | set_b1))

    set_a2, set_b2 = ngram_set(toks_a, 2), ngram_set(toks_b, 2)
    bi = len(set_a2 & set_b2) / max(1, len(set_a2 | set_b2))

    return 0.45 * uni + 0.55 * bi


def count_sentences(text: str) -> int:
    parts = [p.strip() for p in re.split(r"[.!?…]+", text) if p.strip()]
    return max(1, len(parts)) if text.strip() else 0


class QualityGate:
    """Validates candidate quotes before displaying them to the user."""

    def __init__(
        self,
        min_words: int = 10,
        max_words: int = 45,
        max_sentences: int = 2,
        max_similarity: float = 0.45,
        cliche_patterns: Sequence[str] = CLICHE_PATTERNS,
    ) -> None:
        self.min_words = min_words
        self.max_words = max_words
        self.max_sentences = max_sentences
        self.max_similarity = max_similarity
        self.cliche_patterns = tuple(p.lower() for p in cliche_patterns)

    def check(
        self,
        raw_text: str,
        recent_quotes: Sequence[str] = (),
    ) -> QualityCheckResult:
        cleaned = clean_quote_text(raw_text)
        reasons: list[str] = []

        if not cleaned:
            return QualityCheckResult(False, ("empty_text",), "")

        if _EMOJI_RE.search(cleaned):
            reasons.append("contains_emoji")

        words = tokenize(cleaned)

        if _FOREIGN_SCRIPT_RE.search(cleaned):
            reasons.append("foreign_script")
        elif _vietnamese_word_ratio(words) < 0.35:
            reasons.append("not_vietnamese")

        if not cleaned.endswith(_VALID_ENDINGS):
            reasons.append("incomplete_sentence")

        if len(words) < self.min_words:
            reasons.append(f"too_short:{len(words)}")
        elif len(words) > self.max_words:
            reasons.append(f"too_long:{len(words)}")

        if _has_repeated_word_run(words, min_run=3):
            reasons.append("repeated_words")

        sentences = count_sentences(cleaned)
        if sentences > self.max_sentences:
            reasons.append(f"too_many_sentences:{sentences}")

        lowered = cleaned.lower()
        for pattern in self.cliche_patterns:
            if pattern in lowered:
                reasons.append(f"cliche:{pattern}")
                break

        for prev in recent_quotes:
            if not prev:
                continue
            if prev.strip().lower() == lowered:
                reasons.append("exact_duplicate")
                break
            sim = text_similarity(cleaned, prev)
            if sim >= self.max_similarity:
                reasons.append(f"too_similar:{sim:.2f}")
                break

        return QualityCheckResult(
            passed=len(reasons) == 0,
            reasons=tuple(reasons),
            cleaned_text=cleaned,
        )
