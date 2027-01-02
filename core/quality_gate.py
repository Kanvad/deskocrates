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

# High-frequency motifs that small models tend to overuse across consecutive quotes.
OVERUSED_MOTIFS: tuple[str, ...] = (
    "màn hình",
    "cà phê",
    "đồng hồ",
    "bàn phím",
    "mí mắt",
    "bộ não",
    "ghế xoay",
    "tiết kiệm điện",
    "trọng lực",
    "quán tính",
    "bảng tính",
    "thẻ trình duyệt",
    "tab",
    "báo thức",
    "cơn buồn ngủ",
    "hộp thư",
    "điện thoại",
    "danh sách việc",
)

_MOTIF_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (motif, re.compile(rf"(?<!\w){re.escape(motif)}(?!\w)", flags=re.IGNORECASE | re.UNICODE))
    for motif in OVERUSED_MOTIFS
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

# Fixed weekday & clock-time detectors (for Rolling Pool and stateless dataset hygiene)
_WEEKDAY_RE = re.compile(
    r"\b(?:chủ\s+nhật|thứ\s+(?:hai|ba|tư|năm|sáu|bảy|[2-7]))\b",
    flags=re.IGNORECASE,
)
_WEEKDAY_CAP_RE = re.compile(r"\bThứ\s+(?:Hai|Ba|Tư|Năm|Sáu|Bảy)\b")
_WEEKDAY_BEFORE_RE = re.compile(
    r"\b(?:sáng|trưa|chiều|tối|đêm|khuya|ngày|mỗi|hôm|vào|từ|qua|sang)\s+$",
    flags=re.IGNORECASE,
)
_WEEKDAY_AFTER_RE = re.compile(
    r"^\s+(?:tuần|này|trước|sau|hàng|nào)\b",
    flags=re.IGNORECASE,
)
_ORDINAL_BEFORE_RE = re.compile(
    r"\b(?:trang|câu|lần|bước|phần|tầng|ô|dòng|chiếc|ly|tách|thư|tờ|bài|mục|hạng|số|tập|chương|người|kẻ|điều|việc|cái)\s+$",
    flags=re.IGNORECASE,
)
_ORDINAL_AFTER_RE = re.compile(r"^\s+(?:mươi|trăm|nghìn|triệu|tỷ|lăm)\b", flags=re.IGNORECASE)

_CLOCK_NUM_RE = re.compile(
    r"\b(?:[01]?\d|2[0-3])\s*(?:h\d{0,2}|:\d{2})\b",
    flags=re.IGNORECASE,
)
_CLOCK_SPOKEN_RE = re.compile(
    r"\b(?:không|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười|mười\s+một|mười\s+hai|\d{1,2})\s+giờ"
    r"(?:\s+(?:sáng|trưa|chiều|tối|đêm|khuya|rưỡi|kém|đúng|hai\s+mươi|ba\s+mươi|bốn\s+mươi|năm\s+mươi|mười\s+lăm|mười|năm))?\b",
    flags=re.IGNORECASE,
)
_CLOCK_SUFFIX_RE = re.compile(
    r"\bgiờ\s+(?:sáng|trưa|chiều|tối|đêm|khuya|rưỡi|kém|đúng|hai\s+mươi|ba\s+mươi|bốn\s+mươi|năm\s+mươi|mười\s+lăm|mười|năm)\b",
    flags=re.IGNORECASE,
)
_DURATION_BEFORE_RE = re.compile(
    r"\b(?:trong|suốt|hơn|mất|tốn|thêm|vỏn\s+vẹn|cách|cả|kéo\s+dài|được|ngồi|ngủ|chờ|đợi|làm|chạy|đọc|nhìn|nghỉ|vòng)\s+"
    r"(?:khoảng\s+|gần\s+|đúng\s+|chừng\s+|tới\s+|đến\s+|hơn\s+)?$",
    flags=re.IGNORECASE,
)
_HALF_HOUR_RE = re.compile(
    r"\b(?:một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười|mười\s+một|mười\s+hai)\s+rưỡi\b",
    flags=re.IGNORECASE,
)
_HALF_HOUR_BEFORE_RE = re.compile(
    r"\b(?:đến|tới|lúc|tầm|khoảng|vào|từ|quá|trước|sau|đúng|gần|sang|sáng|trưa|chiều|tối|đêm)\s+$",
    flags=re.IGNORECASE,
)
_NON_TIME_UNIT_AFTER_RE = re.compile(
    r"^\s+(?:triệu|nghìn|tỷ|lít|cân|ký|kg|phần|tiếng|giờ|tháng|năm|ngày|phút|mét|cm|tầng|cốc|ly|chén|bát|tô|gói|tờ|trang)\b",
    flags=re.IGNORECASE,
)


def find_fixed_time_reasons(text: str) -> tuple[str, ...]:
    """Detect hardcoded weekdays or narrow clock times while avoiding ordinals and durations."""
    reasons: list[str] = []

    for match in _WEEKDAY_RE.finditer(text):
        token = match.group(0)
        normalized = re.sub(r"\s+", " ", token.lower())
        if normalized == "chủ nhật":
            reasons.append(f"fixed_weekday:{token}")
            break
        before = text[max(0, match.start() - 24) : match.start()]
        after = text[match.end() : match.end() + 20]
        if _ORDINAL_AFTER_RE.search(after) or _ORDINAL_BEFORE_RE.search(before):
            continue
        if (
            _WEEKDAY_CAP_RE.fullmatch(token)
            or re.search(r"[2-7]$", token)
            or _WEEKDAY_BEFORE_RE.search(before)
            or _WEEKDAY_AFTER_RE.search(after)
        ):
            reasons.append(f"fixed_weekday:{token}")
            break

    clock_found: str | None = None
    for match in _CLOCK_NUM_RE.finditer(text):
        before = text[max(0, match.start() - 28) : match.start()]
        if ":" not in match.group(0) and _DURATION_BEFORE_RE.search(before):
            continue
        clock_found = match.group(0)
        break

    if clock_found is None:
        for match in _CLOCK_SPOKEN_RE.finditer(text):
            before = text[max(0, match.start() - 28) : match.start()]
            if not _CLOCK_SUFFIX_RE.search(match.group(0)) and _DURATION_BEFORE_RE.search(before):
                continue
            clock_found = match.group(0)
            break

    if clock_found is None:
        for match in _HALF_HOUR_RE.finditer(text):
            before = text[max(0, match.start() - 24) : match.start()]
            after = text[match.end() : match.end() + 20]
            if _NON_TIME_UNIT_AFTER_RE.search(after):
                continue
            if _HALF_HOUR_BEFORE_RE.search(before):
                clock_found = match.group(0)
                break

    if clock_found is not None:
        reasons.append(f"fixed_clock_time:{clock_found}")

    return tuple(reasons)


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


def find_overused_motif(
    candidate: str,
    recent_window: Sequence[str],
    max_hits: int = 2,
) -> str | None:
    """Return the first tracked motif that is already saturated in recent_window."""
    if max_hits <= 0 or not recent_window:
        return None
    for motif, pattern in _MOTIF_PATTERNS:
        if not pattern.search(candidate):
            continue
        hits = sum(1 for prev in recent_window if prev and pattern.search(prev))
        if hits >= max_hits:
            return motif
    return None


class QualityGate:
    """Validates candidate quotes before displaying them to the user."""

    def __init__(
        self,
        min_words: int = 10,
        max_words: int = 45,
        max_sentences: int = 2,
        max_similarity: float = 0.45,
        cliche_patterns: Sequence[str] = CLICHE_PATTERNS,
        reject_fixed_time: bool = True,
        motif_cooldown_window: int = 5,
        max_motif_hits_in_window: int = 2,
    ) -> None:
        self.min_words = min_words
        self.max_words = max_words
        self.max_sentences = max_sentences
        self.max_similarity = max_similarity
        self.cliche_patterns = tuple(p.lower() for p in cliche_patterns)
        self.reject_fixed_time = reject_fixed_time
        self.motif_cooldown_window = max(0, int(motif_cooldown_window))
        self.max_motif_hits_in_window = max(1, int(max_motif_hits_in_window))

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

        if self.reject_fixed_time:
            reasons.extend(find_fixed_time_reasons(cleaned))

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

        if self.motif_cooldown_window > 0 and recent_quotes:
            window = [q for q in recent_quotes if q][: self.motif_cooldown_window]
            overused = find_overused_motif(
                cleaned,
                recent_window=window,
                max_hits=self.max_motif_hits_in_window,
            )
            if overused is not None:
                reasons.append(f"overused_motif:{overused}")

        return QualityCheckResult(
            passed=len(reasons) == 0,
            reasons=tuple(reasons),
            cleaned_text=cleaned,
        )
