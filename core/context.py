"""Automatic context collection and time-of-day voice profiles (zero user input)."""

from __future__ import annotations

from datetime import datetime, time
from typing import Sequence

from core.models import AppConfig, ContextSnapshot, VoiceProfile

TIME_SLOTS: tuple[str, ...] = (
    "morning",
    "noon",
    "afternoon",
    "evening",
)

VOICE_PROFILES: dict[str, VoiceProfile] = {
    "morning": VoiceProfile(
        slot="morning",
        label="Buổi sáng",
        notification_title="Triết lý buổi sáng",
        tone_summary="Tỉnh táo, sắc sảo, nhịp nhanh, châm biếm nhẹ thói quen lập kế hoạch",
        style_instructions=(
            "Giọng tỉnh táo, sắc sảo, nhịp câu gọn và nhanh, châm biếm nhẹ sự tự tin đầu ngày, "
            "cà phê, thói quen lập kế hoạch to lớn và mở quá nhiều tab."
        ),
    ),
    "noon": VoiceProfile(
        slot="noon",
        label="Buổi trưa",
        notification_title="Triết lý buổi trưa",
        tone_summary="Lơ mơ, chậm nhịp, hơi vô tri duyên dáng về cơm trưa và cơn buồn ngủ",
        style_instructions=(
            "Giọng lơ mơ, chậm nhịp, hơi vô tri duyên dáng, xoay quanh cơn buồn ngủ sau bữa trưa, "
            "trọng lực của mặt bàn và sự đứt gãy giữa nửa sáng với nửa chiều."
        ),
    ),
    "afternoon": VoiceProfile(
        slot="afternoon",
        label="Buổi chiều",
        notification_title="Triết lý buổi chiều",
        tone_summary="Cạn pin, điềm tĩnh kiểu chịu trận (dry deadpan), tự trào nhẹ nhàng",
        style_instructions=(
            "Giọng cạn pin, điềm tĩnh tỉnh bơ (dry deadpan), tự trào nhẹ nhàng về việc tồn tại "
            "bằng quán tính, não chạy chế độ tiết kiệm điện và thương lượng với đồng hồ."
        ),
    ),
    "evening": VoiceProfile(
        slot="evening",
        label="Buổi tối",
        notification_title="Triết lý buổi tối",
        tone_summary="Thả lỏng, dí dỏm thân mật, pha chút trầm lắng cuối ngày",
        style_instructions=(
            "Giọng thả lỏng, dí dỏm thân mật, pha chút trầm lắng cuối ngày, nói về nghịch lý "
            "của sự rảnh rỗi buổi tối, việc trì hoãn cả chuyện nghỉ ngơi và lời hứa ngủ sớm."
        ),
    ),
}


def resolve_time_slot(dt: datetime) -> str:
    """Map local hour to one of four distinct mood/voice time slots."""
    hour = dt.hour
    if 5 <= hour < 11:
        return "morning"
    if 11 <= hour < 14:
        return "noon"
    if 14 <= hour < 18:
        return "afternoon"
    return "evening"


def next_time_slot(slot: str) -> str:
    """Return the next time slot in the 4-slot daily cycle."""
    if slot not in TIME_SLOTS:
        return TIME_SLOTS[0]
    idx = TIME_SLOTS.index(slot)
    return TIME_SLOTS[(idx + 1) % len(TIME_SLOTS)]


def _parse_hhmm(value: str, fallback: time) -> time:
    try:
        parts = value.strip().split(":")
        if len(parts) != 2:
            return fallback
        return time(hour=int(parts[0]), minute=int(parts[1]))
    except (ValueError, TypeError):
        return fallback


def is_in_quiet_hours(dt: datetime, config: AppConfig) -> bool:
    """Return True if dt falls inside configured Quiet Hours."""
    if not config.quiet_hours_enabled:
        return False
    start = _parse_hhmm(config.quiet_start, time(23, 0))
    end = _parse_hhmm(config.quiet_end, time(7, 0))
    current = dt.time().replace(second=0, microsecond=0)
    if start == end:
        return False
    if start < end:
        return start <= current < end
    # Overnight window, e.g. 23:00 -> 07:00
    return current >= start or current < end


def build_context(
    now: datetime,
    recent_quotes: Sequence[str] = (),
    time_slot: str | None = None,
) -> ContextSnapshot:
    """Assemble an automatic, day-independent ContextSnapshot."""
    slot = time_slot if time_slot in VOICE_PROFILES else resolve_time_slot(now)
    voice = VOICE_PROFILES[slot]
    return ContextSnapshot(
        timestamp=now,
        time_slot=slot,
        voice=voice,
        recent_quotes=tuple(recent_quotes),
    )
