"""Automatic context collection and time-of-day voice profiles (zero user input)."""

from __future__ import annotations

from datetime import datetime, time
from typing import Sequence

from core.models import AppConfig, ArcState, ContextSnapshot, VoiceProfile


TIME_SLOTS: tuple[str, ...] = (
    "morning",
    "noon",
    "afternoon",
    "evening",
    "late_night",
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
        tone_summary="Thả lỏng, dí dỏm thân mật, phân vân giữa nghỉ ngơi và làm tiếp",
        style_instructions=(
            "Giọng thả lỏng, dí dỏm thân mật, nói về nghịch lý của sự rảnh rỗi buổi tối, "
            "việc trì hoãn cả chuyện nghỉ ngơi và lời hứa ngủ sớm."
        ),
    ),
    "late_night": VoiceProfile(
        slot="late_night",
        label="Đêm khuya",
        notification_title="Triết lý đêm khuya",
        tone_summary="Trầm lắng, sâu sắc bất ngờ rồi bẻ lái hóm hỉnh ở cuối câu",
        style_instructions=(
            "Giọng trầm lắng, mở đầu nghe sâu sắc như triết gia nửa đêm rồi bẻ lái nhẹ hóm hỉnh "
            "ở vế cuối, tự biết mình sắp hối hận vào sáng mai."
        ),
    ),
}

DAY_OF_WEEK_VI: tuple[str, ...] = (
    "Thứ Hai",
    "Thứ Ba",
    "Thứ Tư",
    "Thứ Năm",
    "Thứ Sáu",
    "Thứ Bảy",
    "Chủ Nhật",
)


def resolve_time_slot(dt: datetime) -> str:
    """Map local hour to one of five distinct mood/voice time slots."""
    hour = dt.hour
    if 5 <= hour < 11:
        return "morning"
    if 11 <= hour < 14:
        return "noon"
    if 14 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "late_night"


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
    session_start: datetime,
    today_count: int,
    recent_quotes: Sequence[str],
    arc_state: ArcState | None = None,
    active_arc_title: str | None = None,
) -> ContextSnapshot:
    """Assemble an automatic ContextSnapshot without requiring user input."""
    slot = resolve_time_slot(now)
    voice = VOICE_PROFILES[slot]
    weekday_idx = now.weekday()
    session_minutes = max(0, int((now - session_start).total_seconds() // 60))
    state = arc_state or ArcState()
    return ContextSnapshot(
        timestamp=now,
        time_slot=slot,
        voice=voice,
        day_of_week_vi=DAY_OF_WEEK_VI[weekday_idx],
        is_weekend=weekday_idx >= 5,
        session_minutes=session_minutes,
        today_count=max(0, today_count),
        recent_quotes=tuple(recent_quotes),
        active_arc_id=state.active_arc_id,
        active_arc_title=active_arc_title,
        active_step_index=state.next_beat_index,
    )
