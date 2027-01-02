"""Abstract provider interface and unified stateless prompt builder."""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod

from core.models import ContextSnapshot, QuoteResult

SYSTEM_PROMPT = (
    "Bạn là một người quan sát đời thường viết các câu triết lý ngắn bằng tiếng Việt, "
    "hài hước kiểu tỉnh bơ và thay đổi giọng điệu rõ rệt theo khung giờ trong ngày. "
    "Quy tắc bắt buộc:\n"
    "- Chỉ trả về đúng 1 hoặc 2 câu ngắn (12 đến 40 từ), không tiêu đề, không giải thích.\n"
    "- Không dùng emoji, không dùng dấu ngoặc kép bao ngoài, không viết kiểu đạo lý sáo rỗng "
    "hay khẩu hiệu truyền động lực.\n"
    "- Nếu có câu trước cùng khung giờ, hãy nối tiếp ý hoặc ẩn dụ một cách tự nhiên như cùng "
    "một dòng suy nghĩ."
)


def build_user_turn(
    context: ContextSnapshot,
    retry_hint: str | None = None,
    max_recent: int = 1,
) -> str:
    """Build the stateless user turn (time slot + voice + optional recent thread)."""
    lines = [
        f"Khung giờ: {context.voice.label} ({context.time_slot}).",
        f"Giọng điệu bắt buộc: {context.voice.style_instructions}",
    ]
    recent = [q.strip() for q in context.recent_quotes[: max(0, max_recent)] if q.strip()]
    if recent:
        lines.append("Các câu gần nhất (mới nhất ở cuối):")
        for item in reversed(recent):
            lines.append(f"- {item}")
        lines.append(
            "Hãy viết câu tiếp theo nối mạch tự nhiên với dòng suy nghĩ trên, không lặp lại từ ngữ."
        )
    else:
        hint = (context.topic_hint or "").strip()
        if hint:
            lines.append(
                f"Hãy mở một suy nghĩ mới đúng giọng khung giờ này, lấy cảm hứng từ góc nhìn: {hint}."
            )
        else:
            lines.append("Hãy mở một suy nghĩ mới đúng giọng khung giờ này.")

    if retry_hint:
        lines.append(f"Lưu ý sửa lỗi lần trước: {retry_hint}.")
    return "\n".join(lines)


def build_prompt(
    context: ContextSnapshot,
    retry_hint: str | None = None,
    max_recent: int = 1,
) -> str:
    """Build the unified prefix-cache-friendly single-turn prompt for llama.cpp.

    Matches training's merged system+user format (`SYSTEM_PROMPT + "\\n\\n" + user_turn`)
    so training, inference, and --prompt-cache KV reuse align 100%.
    """
    user_turn = build_user_turn(context, retry_hint=retry_hint, max_recent=max_recent)
    return f"{SYSTEM_PROMPT}\n\n{user_turn}"


class ProviderError(RuntimeError):
    """Raised when the local AI provider fails or is unavailable."""


class QuoteProvider(ABC):
    name: str = "base"

    @abstractmethod
    def generate(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        """Generate a single QuoteResult for the given ContextSnapshot."""
