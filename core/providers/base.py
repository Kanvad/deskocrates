"""Abstract provider interface and shared prompt builder."""

from __future__ import annotations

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


def build_user_prompt(context: ContextSnapshot, retry_hint: str | None = None) -> str:
    """Build a compact structured prompt carrying time-of-day voice and recent thread."""
    lines = [
        f"Khung giờ: {context.voice.label} ({context.time_slot}).",
        f"Giọng điệu bắt buộc: {context.voice.style_instructions}",
        f"Ngày: {context.day_of_week_vi}. Thời lượng ngồi máy: {context.session_minutes} phút.",
    ]
    recent = [q for q in context.recent_quotes[:3] if q.strip()]
    if recent:
        lines.append("Các câu gần nhất (mới nhất ở cuối):")
        for item in reversed(recent):
            lines.append(f"- {item}")
        lines.append("Hãy viết câu tiếp theo nối mạch tự nhiên với dòng suy nghĩ trên, không lặp lại từ ngữ.")
    else:
        lines.append("Hãy mở một suy nghĩ mới đúng giọng khung giờ này.")

    if retry_hint:
        lines.append(f"Lưu ý sửa lỗi lần trước: {retry_hint}.")
    return "\n".join(lines)


class ProviderError(RuntimeError):
    """Raised when an AI provider fails or is unreachable."""


class QuoteProvider(ABC):
    name: str = "base"

    @abstractmethod
    def generate(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
    ) -> QuoteResult:
        """Generate a single QuoteResult for the given ContextSnapshot."""
