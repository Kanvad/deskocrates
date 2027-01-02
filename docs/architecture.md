# Kiến trúc hệ thống

## 1. Tổng quan luồng xử lý (100% Offline, 0ms Delivery)

Ứng dụng tách biệt hoàn toàn giữa lõi sinh câu (`core/`) và giao diện desktop (`ui/`), không có bất kỳ lời gọi mạng runtime hay daemon AI nền nào.

```text
[Luồng hiển thị — 0ms]
Timer / Nút "Bắn ngay"
        |
        v
QuoteOrchestrator.generate_next()
   |                           |
   | Offline Mạch              | AI Nội bộ (GGUF)
   v                           v
OfflineArcProvider       SQLite quote_pool (pop 0ms theo slot + model_fingerprint)
   |                           | (Có câu)              | (Rỗng / thiếu .gguf)
   +---------------------------+ <---------------------+ (Fallback 0ms Offline)
        |
        v
Lưu quotes_history (SQLite WAL) -> KDE Notification (D-Bus / notify-send) + PyQt6 UI

[Luồng nạp nền Rolling Pool — mỗi 30 giây hoặc bấm nạp tay]
MainWindow (_PoolRefillWorker) -> core/power.py (AC / pin >= ngưỡng)
        |
        v
QuoteOrchestrator.refill_pool_slot()
        |
        v
LlamaCppProvider (bin/llama-completion + mmap .gguf + tmpfs KV cache)
        |
        v
QualityGate (chống lặp với history + pool) -> Lưu ngay từng câu vào quote_pool (TTL 7 ngày)
```

## 2. Bốn khung giờ và giọng điệu tương ứng

Hệ thống sử dụng 4 khung giờ cố định, độc lập với ngày trong tuần và thời lượng phiên ngồi máy để các câu dự trữ trong Rolling Pool (tối đa 7 ngày) luôn khớp ngữ cảnh và tối đa hóa tỷ lệ tái sử dụng KV cache:

| Mã khung giờ | Thời gian | Giọng điệu |
| :--- | :--- | :--- |
| `morning` | 05:00 – 11:00 | Tỉnh táo, sắc sảo, nhịp nhanh, châm biếm nhẹ thói quen lập kế hoạch |
| `noon` | 11:00 – 14:00 | Lơ mơ, chậm nhịp, hơi vô tri duyên dáng xoay quanh cơm trưa và buồn ngủ |
| `afternoon` | 14:00 – 18:00 | Cạn pin, điềm tĩnh kiểu chịu trận (*dry deadpan*), tự trào nhẹ nhàng |
| `evening` | 18:00 – 05:00 | Thả lỏng, dí dỏm thân mật, pha chút trầm lắng cuối ngày |

## 3. Các thành phần chính

- **`core/context.py`**: Ánh xạ giờ địa phương sang 4 khung giờ (`TIME_SLOTS`), cung cấp `VOICE_PROFILES`, `next_time_slot()`, kiểm tra Quiet Hours và dựng `ContextSnapshot` gọn nhẹ (`timestamp`, `time_slot`, `voice`, `recent_quotes`).
- **`core/arc_engine.py`**: Máy trạng thái quản lý 100 mạch suy tư offline cân bằng (25 mạch × 4 khung giờ = 400 câu trong `data/arcs_vi.json`). Mỗi mạch có 4 nhịp liên kết; trạng thái và cooldown lưu trong SQLite.
- **`core/power.py`**: Đọc `/sys/class/power_supply` trên Linux để cho phép nạp nền trên máy bàn, laptop đang cắm sạc AC, hoặc laptop có pin `>= pool_min_battery_pct`.
- **`core/quality_gate.py`**: Bộ kiểm định cho câu do AI sinh ra:
  - Độ dài 10–45 từ, 1–2 câu, kết thúc trọn vẹn, tỷ lệ từ tiếng Việt có dấu `>= 35%`.
  - Từ chối các cụm từ sáo rỗng/giáo điều, lời dẫn hội thoại, lặp từ liên tiếp và emoji.
  - So sánh độ tương đồng n-gram với cả lịch sử gần nhất lẫn các câu đang chờ trong `quote_pool`.
- **`core/providers/`**:
  - `base.py`: `SYSTEM_PROMPT`, `build_user_turn()` và `build_prompt()` duy nhất — khớp 100% từng ký tự với định dạng huấn luyện trong `training/`.
  - `offline_arc.py`: Nguồn mặc định 0ms, dùng `ArcEngine`.
  - `llama_cpp.py`: Gọi trực tiếp binary mỏng `bin/llama-completion` đọc tệp `.gguf` rời thuần qua `mmap` (`--no-repack`, `-fit off`, ưu tiên nền `--prio -1`, tách luồng nhân vật lý `-t` và luồng prefill `-tb`), lưu `--prompt-cache` riêng cho từng khung giờ trên `tmpfs` (`$XDG_RUNTIME_DIR`) kèm chế độ tái sử dụng chỉ-đọc (`--prompt-cache-ro`), đồng thời trả 100% RAM tiến trình về 0 MB sau mỗi câu.
- **`core/storage.py`**: Lưu cấu hình JSON quyền `0600` tại `~/.config/deskocrates/config.json` và SQLite WAL tại `~/.local/share/deskocrates/history.db` với các bảng `quotes_history`, `arc_state`, `arc_usage` và `quote_pool`.
- **`ui/`**:
  - Toàn bộ giao diện PyQt6 thuần văn bản tiếng Việt; `_PoolRefillWorker` chạy nền hỗ trợ hủy sạch (`cancel_event`) và kiểm tra `config_generation`.
  - Icon khay hệ thống vẽ tối giản bằng `QPainter` trên `QPixmap` trong bộ nhớ (được cache); bản AppImage kèm `deskocrates.svg` và PNG cho desktop integration.
