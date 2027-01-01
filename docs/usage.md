# Hướng dẫn sử dụng

## 1. Chạy ứng dụng

```bash
cd /path/to/deskocrates
./run.sh
```

Ứng dụng có cơ chế chống mở trùng tiến trình: nếu đã có một bản đang chạy nền trên System Tray, lần mở tiếp theo sẽ tự đánh thức và đưa cửa sổ đang chạy lên phía trước thay vì bắn trùng thông báo.

## 2. Điều khiển cơ bản

- **Bắn một câu ngay:** Bấm nút `Bắn một câu ngay` trên cửa sổ chính hoặc chuột phải vào biểu tượng chữ `D` ở System Tray rồi chọn `Bắn một câu ngay`.
- **Đổi chu kỳ định kỳ:** Chọn nhanh `15p`, `30p`, `45p`, `60p` hoặc đặt số phút tùy chỉnh (1–360 phút).
- **Tạm dừng / Tiếp tục:** Dùng nút `Tạm dừng hẹn giờ` trên cửa sổ hoặc trong menu chuột phải của System Tray.
- **Thu gọn xuống nền:** Bấm nút đóng (`X`) của cửa sổ sẽ thu gọn ứng dụng xuống System Tray; bộ đếm vẫn chạy bình thường. Chọn `Thoát hẳn` trong menu Tray nếu muốn tắt hoàn toàn.
- **Lịch sử & Lưu câu hay:** Mọi câu đã hiện đều lưu trong SQLite. Bạn có thể bấm `Lưu` để đánh dấu câu tâm đắc hoặc `Copy` để sao chép nhanh.

## 3. Cài đặt nâng cao

Mở mục `Cài đặt` ở góc trên bên phải cửa sổ chính để chỉnh:

- **Giờ yên lặng (Quiet Hours):** Tạm ngừng bắn thông báo tự động trong khung giờ ngủ (ví dụ `23:00` đến `07:00`). Nút bấm thủ công vẫn hoạt động bình thường.
- **Khởi động cùng hệ thống:** Tự tạo hoặc xóa tệp `.desktop` trong `~/.config/autostart/deskocrates.desktop`.
- **Nguồn sinh câu:**
  - `Offline Mạch`: Chạy 100% offline từ `data/arcs_vi.json`, phản hồi tức thì.
  - `AI Nội bộ GGUF (nhúng sẵn, không cần Ollama)`: Chạy trực tiếp tệp `.gguf` qua binary `bin/llama-completion` đi kèm ứng dụng (không cần cài hay chạy `ollama serve`). Ứng dụng tự lưu KV Cache phần hướng dẫn tĩnh trên RAM `tmpfs`, tự ngầm sinh trước 1 câu kế tiếp (`Prefetch`) để bấm là hiện ngay 0ms, và giải phóng 100% RAM của model ngay khi tiến trình con kết thúc. Nếu để trống đường dẫn model, ứng dụng tự tìm `deskocrates.gguf` đặt cạnh file `.AppImage` hoặc trong `~/.local/share/deskocrates/models/`.
  - `Ollama Local (Hybrid)`: Gọi model nhẹ chạy local qua Ollama, tự giải phóng RAM sau `keep_alive` giây.
  - `API Tương thích OpenAI (Hybrid)`: Hỗ trợ các endpoint chuẩn OpenAI-compatible (như Gemini OpenAI-compatible endpoint). Tự động fallback về `Offline Mạch` khi mất mạng.

## 4. Chạy và đóng gói bản AppImage độc lập

Để tạo file `dist/Deskocrates-x86_64.AppImage` tự chứa toàn bộ Python, PyQt6, D-Bus và `bin/llama-completion`:

```bash
# Tự động biên dịch bin/llama-completion (mặc định GGML_NATIVE=OFF cho bản portable; truyền --native nếu chỉ chạy trên máy này) và đóng gói AppImage
python3 packaging/appimage/build_appimage.py --link-model
```

Để đóng gói AppImage tương thích đa distro (nền Ubuntu 22.04 / glibc 2.35), sử dụng container `packaging/appimage/Dockerfile.build`.

Khi mang sang thư mục hoặc máy Linux khác, đặt tệp model `.gguf` (ví dụ `deskocrates.gguf`) **nằm cùng thư mục ở bên ngoài file `.AppImage`** (không nén vào trong SquashFS để hệ điều hành `mmap` trực tiếp tốc độ cao), sau đó chạy trực tiếp `./Deskocrates-x86_64.AppImage`.

## 5. Vị trí dữ liệu người dùng

- Cấu hình: `~/.config/deskocrates/config.json`
- Cơ sở dữ liệu lịch sử & trạng thái mạch: `~/.local/share/deskocrates/history.db`

## 6. Xử lý sự cố nhanh

- **Không thấy popup thông báo trên KDE:** Kiểm tra bằng `./run.sh --once` trong terminal và đảm bảo chế độ *Do Not Disturb* trên KDE chưa bật. Ứng dụng ưu tiên gọi trực tiếp D-Bus `org.freedesktop.Notifications` nên vẫn chạy tốt ngay cả khi `notify-send` trên hệ thống bị lỗi thư viện.
- **Ollama không phản hồi:** Khởi động dịch vụ bằng `ollama serve` (hoặc `systemctl --user start ollama`), sau đó kiểm tra tên model đã nạp bằng `ollama list`.
