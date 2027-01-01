# Hướng dẫn sử dụng

## 1. Chạy ứng dụng

### Từ bản đầy đủ `.tar.gz` (Khuyến nghị cho người dùng cuối)

```bash
tar -xzf Deskocrates-<version>-linux-x86_64-full.tar.gz
cd Deskocrates-<version>-linux-x86_64
sha256sum -c SHA256SUMS.txt
chmod +x Deskocrates-x86_64.AppImage
./Deskocrates-x86_64.AppImage
```

Thay `<version>` bằng phiên bản phát hành tương ứng (theo tên gói tải về).

Tệp `deskocrates.gguf` nằm sẵn cùng thư mục nên khi bật chế độ **AI Nội bộ (GGUF)**, ứng dụng tự động nhận model và nạp kho câu dự trữ ở nền.

### Từ mã nguồn

```bash
cd /path/to/deskocrates
./run.sh
```

Ứng dụng có cơ chế chống mở trùng tiến trình: nếu đã có một bản đang chạy nền trên System Tray, lần mở tiếp theo sẽ tự đánh thức và đưa cửa sổ đang chạy lên phía trước thay vì bắn trùng thông báo.

## 2. Điều khiển cơ bản

- **Bắn một câu ngay (0ms):** Bấm nút `Bắn một câu ngay` trên cửa sổ chính hoặc chuột phải vào biểu tượng chữ `D` ở System Tray rồi chọn `Bắn một câu ngay`. Dù ở chế độ `Offline Mạch` hay `AI Nội bộ (GGUF)`, ứng dụng đều trả câu tức thì **0ms** (không khóa giao diện).
- **Đổi chu kỳ định kỳ:** Chọn nhanh `15p`, `30p`, `45p`, `60p` hoặc đặt số phút tùy chỉnh (1–360 phút).
- **Tạm dừng / Tiếp tục:** Dùng nút `Tạm dừng hẹn giờ` trên cửa sổ hoặc trong menu chuột phải của System Tray.
- **Thu gọn xuống nền:** Bấm nút đóng (`X`) của cửa sổ sẽ thu gọn ứng dụng xuống System Tray; bộ đếm vẫn chạy bình thường. Chọn `Thoát hẳn` trong menu Tray nếu muốn tắt hoàn toàn.
- **Lịch sử & Lưu câu hay:** Mọi câu đã hiện đều lưu trong SQLite. Bạn có thể bấm `Lưu` để đánh dấu câu tâm đắc hoặc `Copy` để sao chép nhanh.

## 3. Cài đặt nâng cao & Kho câu AI dự trữ (Rolling Pool)

Mở mục `Cài đặt` ở góc trên bên phải cửa sổ chính để chỉnh:

- **Giờ yên lặng (Quiet Hours):** Tạm ngừng bắn thông báo tự động và tạm ngừng nạp nền trong khung giờ ngủ (ví dụ `23:00` đến `07:00`). Nút bấm thủ công vẫn hoạt động bình thường.
- **Khởi động cùng hệ thống:** Tự tạo hoặc xóa tệp `.desktop` trong `~/.config/autostart/deskocrates.desktop`.
- **Nguồn sinh câu (100% offline):**
  - `Offline Mạch`: Dùng 100 mạch biên soạn sẵn trong `data/arcs_vi.json` (400 câu, 4 khung giờ), 0ms, 0% CPU.
  - `AI Nội bộ GGUF`: Chạy trực tiếp tệp `.gguf` qua binary `bin/llama-completion` đi kèm ứng dụng. Nếu để trống đường dẫn model, ứng dụng chỉ dùng model `.gguf` đặt cạnh file `.AppImage` (hoặc đường dẫn trong biến `DESKOCRATES_MODEL_PATH`). Chạy từ mã nguồn thì cần chọn đường dẫn model trong `Cài đặt`.
- **Kho câu AI dự trữ (Rolling Pool):**
  - Hiển thị trực tiếp số câu sẵn của cả 4 khung giờ (`Sáng | Trưa | Chiều | Tối`).
  - **Số câu trữ mỗi khung giờ (`2–15`, mặc định `5`):** Ứng dụng tự nạp bù ở nền khi số câu còn dưới ngưỡng thấp (`2`), giữ nguyên qua ngày mới và tự dọn câu chưa đọc quá **7 ngày**.
  - **Ngưỡng pin tự nạp nền (`0–80%`, mặc định `30%`):** Máy bàn hoặc laptop đang cắm sạc AC luôn được nạp nền; laptop chạy pin sẽ tạm hoãn tự nạp nền nếu pin thấp hơn ngưỡng này.
  - **Nạp kho câu AI ngay:** Chủ động nạp đầy cả 4 khung giờ ngay ở nền (bỏ qua ngưỡng pin).
  - **Xóa kho câu chờ:** Xóa sạch các câu chưa đọc trong bảng `quote_pool`.

## 4. Đóng gói bản AppImage gọn và bản đầy đủ `.tar.gz`

```bash
# Đóng gói cả bản gọn .AppImage (~50 MB) lẫn bản đầy đủ .tar.gz kèm model .gguf
python3 packaging/appimage/build_appimage.py --bundle-tar --model-path training/deskocrates-q4_k_m.gguf

# Đóng gói lại nhanh bản .tar.gz khi vừa train xong model .gguf mới (tái sử dụng AppImage cũ)
python3 packaging/appimage/build_appimage.py --bundle-only --model-path path/to/deskocrates-v2.gguf
```

Để build bản tương thích đa distro (nền Ubuntu 22.04 / glibc 2.35), sử dụng container `packaging/appimage/Dockerfile.build` — container tự động đóng gói thêm `.tar.gz` nếu phát hiện `/src/training/deskocrates-q4_k_m.gguf`.

**Thay model tự train:** Chỉ cần thay tệp `deskocrates.gguf` nằm cạnh file `.AppImage` (hoặc chọn tệp `.gguf` mới trong `Cài đặt`). Deskocrates tự nhận dấu vân tay (`fingerprint`) của model mới và làm mới kho câu dự trữ.

## 5. Vị trí dữ liệu người dùng

- Cấu hình: `~/.config/deskocrates/config.json` (quyền `0600`)
- Cơ sở dữ liệu lịch sử, trạng thái mạch & Rolling Pool: `~/.local/share/deskocrates/history.db`
- Bộ đệm KV Cache tạm của `llama.cpp`: `$XDG_RUNTIME_DIR/deskocrates/` (tự dọn khi đổi model)

## 6. Xử lý sự cố nhanh

- **Không thấy popup thông báo trên KDE:** Kiểm tra bằng `./run.sh --once` trong terminal và đảm bảo chế độ *Do Not Disturb* trên KDE chưa bật. Ứng dụng ưu tiên gọi trực tiếp D-Bus `org.freedesktop.Notifications` nên vẫn chạy tốt ngay cả khi `notify-send` trên hệ thống bị lỗi thư viện.
- **Chuyển sang AI Nội bộ nhưng vẫn thấy báo tạm dùng Offline Mạch:** Kiểm tra trong `Cài đặt -> Trạng thái GGUF` xem đã có cả `Engine: llama-completion` và `Model: *.gguf`, sau đó bấm `Nạp kho câu AI ngay` nếu kho câu đang rỗng.
