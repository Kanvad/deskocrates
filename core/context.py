"""Automatic context collection and time-of-day voice profiles (zero user input)."""

from __future__ import annotations

import random
import re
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

SLOT_TOPIC_HINTS: dict[str, tuple[str, ...]] = {
    "morning": (
        "tiếng ấm nước sôi đầu ngày",
        "dòng người dừng đèn đỏ buổi sớm",
        "chiếc áo khoác vội khoác lên vai",
        "sự tự tin lúc mới viết danh sách việc cần làm",
        "chùm chìa khóa hay trốn đúng lúc sắp ra cửa",
        "nắng sớm chiếu xiên qua khung cửa",
        "thói quen hẹn thêm năm phút nữa rồi mới dậy",
        "tiếng bước chân vội vã ngoài hành lang",
        "chiếc cốc sạch đầu tiên trên bàn làm việc",
        "cảm giác mọi việc khó đều trông nhỏ lại vào đầu ngày",
        "tờ giấy nhớ dán đầy quyết tâm ngay ngắn",
        "câu chuyện chọn món ăn sáng tốn nhiều nghị lực hơn tưởng tượng",
        "âm thanh gõ phím hăng hái lúc vừa ngồi vào chỗ",
        "thói quen dọn gọn góc bàn trước khi chịu bắt tay vào việc chính",
        "cơn gió sớm làm tỉnh cả những ý định còn mơ hồ",
        "lời hứa hôm nay sẽ làm việc thật tập trung không xao nhãng",
        "chiếc ba lô nặng hơn hẳn chỉ vì mang theo quá nhiều dự phòng",
        "tin nhắn chào ngày mới ngắn gọn hơn cả dấu chấm câu",
        "chậu cây nhỏ bên bệ cửa đón ánh sáng đầu tiên",
        "sự hào phóng khi ký nhận quá nhiều đầu việc lúc còn sung sức",
    ),
    "noon": (
        "câu hỏi khó nhất trong ngày là ăn gì cho hợp lý",
        "hộp cơm tự mang theo chứa cả kỳ vọng từ tối qua",
        "cơn gió quạt máy thổi đều như ru ngủ",
        "bóng nắng đứng thẳng ngoài sân làm mọi thứ chậm lại",
        "khoảnh khắc ăn xong thấy mọi tham vọng bỗng trở nên dịu dàng",
        "chiếc gối tựa lưng bỗng có sức thuyết phục kỳ lạ",
        "cuộc tranh luận nghiêm túc quanh bàn ăn chỉ vì một món phụ",
        "sự im ắng lạ lùng của căn phòng giữa hai nửa ngày",
        "ly nước đá tan dần nhanh hơn tốc độ quyết định",
        "đôi mắt đọc cùng một dòng chữ tới lần thứ ba vẫn thấy mới",
        "giấc chợp mắt ngắn nhưng tỉnh dậy ngỡ đã qua một mùa",
        "cảm giác lưng ghế đột ngột êm hơn bình thường rất nhiều",
        "tiếng muỗng đũa khua nhẹ báo hiệu hiệp nghỉ giữa giờ",
        "khoảng trống lơ lửng khi việc sáng chưa xong mà việc chiều chưa bắt đầu",
        "bầu trời đứng gió khiến cả suy nghĩ cũng lười dịch chuyển",
        "mùi đồ ăn thoang thoảng thắng tuyệt đối mọi kế hoạch ăn kiêng",
        "cặp kính hơi trượt xuống sống mũi lúc người ngồi bất động",
        "thói quen hứa chỉ nhắm mắt vài phút để lấy lại phong độ",
        "sự hào phóng của cơ thể khi tự động hạ nhịp mọi hoạt động",
        "bước chân đi lấy nước lọc chậm rãi như dạo công viên",
    ),
    "afternoon": (
        "chiếc ghế xoay lặng lẽ gánh đỡ phần ý chí còn sót lại",
        "gói bánh nhỏ trong ngăn kéo trở thành nguồn viện trợ tinh thần",
        "nắng xiên cuối ngày kéo dài bóng đồ vật trên tường",
        "sự bình thản khi nhìn một đầu việc mới rơi xuống giữa lúc cạn sức",
        "ngụm nước lọc mát giúp khởi động lại vài phần trăm tỉnh táo",
        "niềm vui giản dị khi sửa xong một lỗi nhỏ tưởng chừng vô nghĩa",
        "tên tệp tin mang chữ hoàn chỉnh nhưng vẫn còn nhiều phiên bản phía sau",
        "ánh đèn phòng bật lên báo hiệu ngày làm việc bước vào hiệp phụ",
        "cơn mưa bất chợt ngoài ô kính làm dịu hẳn nhịp vội vã",
        "sự khôn ngoan của việc hạ nhẹ kỳ vọng để giữ tâm trí yên ổn",
        "đoạn tin nhắn ngắn phải đọc lại hai lần mới chắc mình không hiểu nhầm",
        "chiếc tai nghe đeo lên đôi khi chỉ để giữ một khoảng yên tĩnh",
        "thói quen đứng dậy vươn vai như một nghi thức hồi sinh nhẹ nhàng",
        "dòng chữ dài trước mắt bỗng trở thành bài kiểm tra lòng kiên nhẫn",
        "cảm giác nhẹ bẫng khi gạch bỏ được một dòng khỏi việc dang dở",
        "tiếng quạt tản nhiệt quay đều như đang đồng cảm cùng chủ nhân",
        "bầu trời ngả màu dịu mắt nhắc ta sắp đến giờ khép lại ca làm",
        "sự tỉnh táo kỳ lạ bỗng quay lại đúng lúc sắp hết giờ",
        "chiếc bút bi xoay tròn trên tay thay cho lời giải thích dài dòng",
        "tách trà nhạt uống chậm để kéo dài khoảng nghỉ giữa hai việc",
    ),
    "evening": (
        "bộ đồ mặc nhà rộng rãi giúp hạ ngay mọi phòng vệ trong ngày",
        "bữa cơm nóng cuối ngày hóa giải gọn gàng nỗi lo từ ban chiều",
        "đôi dép đi trong nhà mang lại cảm giác tự do không cần ồn ào",
        "ánh đèn vàng dịu làm căn phòng nhỏ trông tử tế hơn hẳn",
        "cuốn sách để đầu giường luôn có sức ru ngủ hiệu quả hơn dự định",
        "thói quen chọn phim lâu hơn cả thời gian thực sự xem",
        "sự tỉnh táo khó hiểu kéo tới đúng lúc ta quyết định đi ngủ sớm",
        "giỏ hàng trực tuyến đầy những món đồ ta chỉ ngắm cho vui mắt",
        "khoảnh khắc đặt điện thoại úp xuống bàn và nghe căn phòng thật yên",
        "lời tự hứa ngày mai sẽ sống kỷ luật như một phiên bản hoàn toàn mới",
        "tấm chăn mỏng kéo lên tận vai như ranh giới khép lại mọi deadline",
        "tiếng côn trùng hay tiếng xe thưa dần ngoài phố lúc trời đã tối",
        "ly nước ấm cuối ngày thay cho dấu chấm hết nhẹ nhàng",
        "cảm giác vừa muốn nghỉ ngơi đường hoàng vừa sợ lãng phí giờ rảnh",
        "cuộc trò chuyện vu vơ lúc tối muộn lại hay hơn cả buổi họp ban ngày",
        "việc dọn nhẹ mặt bàn để sáng mai gặp lại một phiên bản gọn gàng hơn",
        "làn gió mát ngoài ban công thổi bay dư âm vội vã của cả ngày",
        "bản nhạc dịu bật nhỏ vừa đủ làm nền cho vài suy nghĩ lang thang",
        "nghịch lý của việc thức thêm một chút chỉ để tận hưởng quyền được rảnh",
        "sự bao dung cuối ngày khi ta tha thứ cho những việc chưa kịp làm xong",
    ),
}

_HINT_WORD_RE = re.compile(r"[^\W\d_]+", flags=re.UNICODE)


def select_topic_hint(
    time_slot: str,
    recent_quotes: Sequence[str] = (),
    recent_hints: Sequence[str] = (),
    rng: random.Random | None = None,
) -> str:
    """Pick a fresh everyday angle for an opening turn, avoiding recently used motifs."""
    pool = SLOT_TOPIC_HINTS.get(time_slot) or SLOT_TOPIC_HINTS["morning"]
    recent_hint_set = set(recent_hints)
    unused = [hint for hint in pool if hint not in recent_hint_set]
    candidates = unused or list(pool)

    recent_text = " ".join(q.lower() for q in recent_quotes[:6] if q)
    if recent_text:
        fresh: list[str] = []
        for hint in candidates:
            tokens = [tok for tok in _HINT_WORD_RE.findall(hint.lower()) if len(tok) >= 4]
            bigrams = [f"{tokens[i]} {tokens[i + 1]}" for i in range(len(tokens) - 1)]
            if not any(bg in recent_text for bg in bigrams):
                fresh.append(hint)
        if fresh:
            candidates = fresh

    picker = rng if rng is not None else random
    return picker.choice(candidates)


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
    topic_hint: str | None = None,
) -> ContextSnapshot:
    """Assemble an automatic, day-independent ContextSnapshot."""
    slot = time_slot if time_slot in VOICE_PROFILES else resolve_time_slot(now)
    voice = VOICE_PROFILES[slot]
    return ContextSnapshot(
        timestamp=now,
        time_slot=slot,
        voice=voice,
        recent_quotes=tuple(recent_quotes),
        topic_hint=topic_hint.strip() if isinstance(topic_hint, str) and topic_hint.strip() else None,
    )
