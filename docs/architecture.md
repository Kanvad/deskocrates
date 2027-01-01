# Kiến trúc hệ thống

## 1. Tổng quan luồng xử lý

Ứng dụng tách biệt hoàn toàn giữa lõi sinh câu (`core/`) và giao diện desktop (`ui/`), đảm bảo có thể chạy kiểm thử độc lập và thay đổi nguồn sinh câu mà không ảnh hưởng đến UI.

```text
Context Collector (Giờ, Giọng điệu, Thứ, Thời lượng phiên)
        |
        v
Quote Orchestrator  <--->  SQLite Storage (WAL: Lịch sử + Trạng thái mạch)
   |            |
   | Offline    | llama_cpp (GGUF) / Ollama / OpenAI-compatible (Hybrid)
   v            v
Arc Engine   AI Provider ---> Quality Gate (Độ dài, Ngôn ngữ VI, Dấu kết câu,
   |                          Chống lặp từ, Chống sáo rỗng, Chống trùng gần)
   |                                | (Đạt)               | (Rớt / Lỗi)
   +--------------------------------+ <-------------------+ (Fallback)
        |
        v
KDE Notification (D-Bus / notify-send) + PyQt6 UI + Lưu lịch sử
```

## 2. Năm khung giờ và giọng điệu tương ứng

Hệ thống không chỉ thay đổi chủ đề mà còn thay đổi sắc thái diễn đạt theo thời gian thực trong ngày:

| Mã khung giờ | Thời gian | Giọng điệu |
| :--- | :--- | :--- |
| `morning` | 05:00 – 11:00 | Tỉnh táo, sắc sảo, nhịp nhanh, châm biếm nhẹ thói quen lập kế hoạch |
| `noon` | 11:00 – 14:00 | Lơ mơ, chậm nhịp, hơi vô tri duyên dáng xoay quanh cơm trưa và buồn ngủ |
| `afternoon` | 14:00 – 18:00 | Cạn pin, điềm tĩnh kiểu chịu trận (dry deadpan), tự trào |
| `evening` | 18:00 – 22:00 | Thả lỏng, dí dỏm thân mật, phân vân giữa nghỉ ngơi và làm tiếp |
| `late_night` | 22:00 – 05:00 | Trầm lắng, sâu sắc bất ngờ rồi bẻ lái hóm hỉnh ở cuối câu |

## 3. Các thành phần chính

- **`core/context.py`**: Thu thập ngữ cảnh tự động không cần input người dùng (`time_slot`, `voice_profile`, `day_of_week`, `session_minutes`, `today_count`).
- **`core/arc_engine.py`**: Máy trạng thái quản lý mạch suy tư (`Arc`). Mỗi mạch có 3–4 nhịp (`Mở đề -> Leo thang -> Lật kèo -> Dư âm`). Khi đang trong cùng khung giờ, hệ thống đi tiếp nhịp sau; khi xong mạch hoặc đổi khung giờ, hệ thống chọn mạch mới chưa dùng gần đây theo cooldown lưu trong SQLite.
- **`core/quality_gate.py`**: Bộ kiểm định cho câu do AI sinh ra:
  - Độ dài 10–45 từ, 1–2 câu.
  - Từ chối các cụm từ sáo rỗng/giáo điều và emoji.
  - So sánh độ tương đồng n-gram với 30 câu gần nhất để chặn lặp ý.
- **`core/providers/`**:
  - `offline_arc.py`: Nguồn mặc định 0ms, dùng `ArcEngine`.
  - `llama_cpp.py`: Gọi trực tiếp binary mỏng `bin/llama-completion` đọc tệp `.gguf` qua `mmap` mà không cần daemon nền. Tối ưu prompt tiền tố cố định kết hợp `--prompt-cache` trên `tmpfs` (`$XDG_RUNTIME_DIR`) để giảm >50% thời gian đọc prompt mà vẫn trả 100% RAM model về 0 MB sau mỗi lần sinh.
  - `ollama.py`: Gọi API `/api/chat` của Ollama local với `keep_alive` ngắn (mặc định `10s`) để giải phóng RAM ngay sau khi sinh câu.
  - `openai_compat.py`: Gọi bất kỳ endpoint chuẩn `/chat/completions` nào (Gemini OpenAI-compatible, OpenAI, Groq, v.v.) chỉ bằng thư viện chuẩn `urllib`.
- **`core/storage.py`**: Lưu cấu hình tại `~/.config/deskocrates/config.json` và lịch sử/trạng thái mạch bằng SQLite tại `~/.local/share/deskocrates/history.db`.
- **`ui/`**:
  - Toàn bộ chữ giao diện, menu chuột phải System Tray và tiêu đề thông báo là văn bản thuần tiếng Việt, không emoji và không đọc file ảnh/SVG ngoài.
  - Icon khay hệ thống (bắt buộc bởi giao thức StatusNotifierItem của KDE) được vẽ tối giản trực tiếp bằng `QPainter` trên `QPixmap` trong bộ nhớ (được cache để tránh vẽ lại mỗi giây). Bản đóng gói AppImage đính kèm `deskocrates.svg` và PNG để tích hợp menu ứng dụng.
