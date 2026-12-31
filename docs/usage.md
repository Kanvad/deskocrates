# Hướng dẫn sử dụng

## 1. Chạy ứng dụng

```bash
cd /home/rain/Desktop/triet-ly-notify
./run.sh
```

Ứng dụng có cơ chế chống mở trùng tiến trình: nếu đã có một bản đang chạy nền trên System Tray, lần mở tiếp theo sẽ tự thoát nhẹ để tránh bắn trùng thông báo.

## 2. Điều khiển cơ bản

- **Bắn một câu ngay:** Bấm nút `Bắn một câu ngay` trên cửa sổ chính hoặc chuột phải vào biểu tượng chữ `T` ở System Tray rồi chọn `Bắn một câu ngay`.
- **Đổi chu kỳ định kỳ:** Chọn nhanh `15p`, `30p`, `45p`, `60p` hoặc đặt số phút tùy chỉnh (1–360 phút).
- **Tạm dừng / Tiếp tục:** Dùng nút `Tạm dừng hẹn giờ` trên cửa sổ hoặc trong menu chuột phải của System Tray.
- **Thu gọn xuống nền:** Bấm nút đóng (`X`) của cửa sổ sẽ thu gọn ứng dụng xuống System Tray; bộ đếm vẫn chạy bình thường. Chọn `Thoát hẳn` trong menu Tray nếu muốn tắt hoàn toàn.
- **Lịch sử & Lưu câu hay:** Mọi câu đã hiện đều lưu trong SQLite. Bạn có thể bấm `Lưu` để đánh dấu câu tâm đắc hoặc `Copy` để sao chép nhanh.

## 3. Cài đặt nâng cao

Mở mục `Cài đặt` ở góc trên bên phải cửa sổ chính để chỉnh:

- **Giờ yên lặng (Quiet Hours):** Tạm ngừng bắn thông báo tự động trong khung giờ ngủ (ví dụ `23:00` đến `07:00`). Nút bấm thủ công vẫn hoạt động bình thường.
- **Khởi động cùng hệ thống:** Tự tạo hoặc xóa tệp `.desktop` trong `~/.config/autostart/triet-ly-notify.desktop`.
- **Nguồn sinh câu:**
  - `Offline Mạch`: Chạy 100% offline từ `data/arcs_vi.json`, phản hồi tức thì.
  - `Ollama Local (Hybrid)`: Gọi model nhẹ chạy local qua Ollama (ví dụ model tự fine-tune `triet-ly`), tự giải phóng RAM sau `keep_alive` giây. Nếu Ollama chưa chạy hoặc câu sinh ra không đạt chuẩn, tự động quay về `Offline Mạch`.
  - `API Tương thích OpenAI (Hybrid)`: Hỗ trợ các endpoint chuẩn OpenAI-compatible (như Gemini OpenAI-compatible endpoint). Tự động fallback về `Offline Mạch` khi mất mạng.

## 4. Vị trí dữ liệu người dùng

- Cấu hình: `~/.config/triet-ly-notify/config.json`
- Cơ sở dữ liệu lịch sử & trạng thái mạch: `~/.local/share/triet-ly-notify/history.db`

## 5. Xử lý sự cố nhanh

- **Không thấy popup thông báo trên KDE:** Kiểm tra bằng `./run.sh --once` trong terminal và đảm bảo chế độ *Do Not Disturb* trên KDE chưa bật. Ứng dụng ưu tiên gọi trực tiếp D-Bus `org.freedesktop.Notifications` nên vẫn chạy tốt ngay cả khi `notify-send` trên hệ thống bị lỗi thư viện.
- **Ollama không phản hồi:** Khởi động dịch vụ bằng `ollama serve` (hoặc `systemctl --user start ollama`), sau đó kiểm tra tên model đã nạp bằng `ollama list`.
