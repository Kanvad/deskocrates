# Deskocrates

Ứng dụng thông báo định kỳ trên Linux (KDE Plasma) **100% offline và riêng tư**, tự động hiển thị những câu triết lý ngắn, hài hước kiểu tỉnh bơ bằng tiếng Việt theo đúng khung giờ trong ngày. Không cần nhập nội dung đầu vào, không cần API key hay server bên ngoài — chỉ cần cài chu kỳ (mặc định 30 phút) hoặc bấm nút để nhận câu mới trong **0ms**.

## Tính năng chính

- **Giọng điệu thay đổi theo 4 khung giờ thực tế:**
  - **Sáng (`05:00–11:00`):** Tỉnh táo, sắc sảo, nhịp nhanh.
  - **Trưa (`11:00–14:00`):** Lơ mơ, chậm nhịp, vô tri duyên dáng.
  - **Chiều (`14:00–18:00`):** Cạn pin, điềm tĩnh tự trào (*dry deadpan*).
  - **Tối (`18:00–05:00`):** Thả lỏng, dí dỏm thân mật, pha chút trầm lắng cuối ngày.
- **2 chế độ nguồn — 100% Offline:**
  - **`Offline Mạch`:** Dùng 100 mạch biên soạn sẵn (25 mạch × 4 khung giờ = 400 câu), 0ms, 0% CPU.
  - **`AI Nội bộ (GGUF)`:** Chạy trực tiếp tệp `.gguf` qua binary `llama-completion` (`llama.cpp`), không cần Ollama hay kết nối mạng, tự xả 100% RAM sau khi sinh câu.
- **Kho câu dự trữ Rolling Pool (phản hồi 0ms):** Trữ sẵn 5 câu / khung giờ trong SQLite, tự nạp bù ở nền khi còn `< 2` câu (an toàn pin laptop: chỉ tự nạp khi cắm sạc AC hoặc pin `>= 30%`), giữ nguyên qua ngày mới và tự dọn câu quá **7 ngày**. Bấm tay hay hẹn giờ đều hiện tức thì **0ms**.
- **Tối giản trên KDE Plasma:** Giao diện PyQt6 thu gọn xuống System Tray, gửi thông báo gốc qua D-Bus (`org.freedesktop.Notifications`, dự phòng `notify-send`).
- **Tự train phong cách riêng:** Thư mục `training/` kèm script chuẩn hóa/kiểm định dữ liệu và Notebook Google Colab để fine-tune model `.gguf` theo giọng điệu riêng và thay nóng vào ứng dụng.

## Yêu cầu hệ thống

- Linux desktop x86_64 có D-Bus Notifications (đã thử nghiệm trên KDE Plasma / Wayland)
- **Bản phát hành (`.tar.gz` / `.AppImage`):** Không cần cài thêm Python hay `PyQt6`.
- **Chạy từ mã nguồn:** Python 3.10+, `PyQt6>=6.4` và tùy chọn `dbus-python>=1.3` (hoặc `notify-send`).

## Bắt đầu nhanh

### Dùng bản phát hành (Khuyến nghị)

Tải gói phát hành từ trang [GitHub Releases](https://github.com/Kanvad/deskocrates/releases):

- **Bản đầy đủ (`Deskocrates-<version>-linux-x86_64-full.tar.gz`):** Gồm `Deskocrates-x86_64.AppImage`, model `deskocrates.gguf` (đặt rời để OS `mmap` trực tiếp), `README.txt` và `SHA256SUMS.txt`.
- **Bản gọn (`Deskocrates-x86_64.AppImage`):** Chỉ ~50 MB, dùng ngay chế độ `Offline Mạch` hoặc tự đặt thêm tệp `.gguf` của bạn.

```bash
tar -xzf Deskocrates-<version>-linux-x86_64-full.tar.gz
cd Deskocrates-<version>-linux-x86_64
sha256sum -c SHA256SUMS.txt
chmod +x Deskocrates-x86_64.AppImage
./Deskocrates-x86_64.AppImage
```

### Chạy từ mã nguồn

```bash
git clone https://github.com/Kanvad/deskocrates.git
cd deskocrates
./run.sh
```

> **Lưu ý:** Chế độ `Offline Mạch` chạy được ngay sau khi clone. Repo không lưu sẵn tệp model `.gguf` hay binary `bin/llama-completion`, nên để dùng `AI Nội bộ (GGUF)` từ mã nguồn bạn cần tự chuẩn bị hai tệp này (xem [Hướng dẫn sử dụng & đóng gói](docs/usage.md)).

## Phát triển & Kiểm thử

```bash
# Chạy unit test
python3 -m unittest discover -s tests -v

# Kiểm tra lint (giống CI)
ruff check .
```

Nếu cần tự build lại bản `.AppImage`, đóng gói `.tar.gz` kèm model mới, hoặc fine-tune giọng điệu riêng, xem chi tiết trong [docs/usage.md](docs/usage.md) và [docs/colab_training_guide.md](docs/colab_training_guide.md).

## Cấu trúc dự án

```text
deskocrates/
├── app.py          # Điểm khởi chạy ứng dụng desktop
├── run.sh          # Script chạy nhanh
├── core/           # Bộ máy mạch offline, Rolling Pool, kiểm tra nguồn điện, QualityGate & llama.cpp
├── data/           # 100 mạch triết lý tiếng Việt offline cân bằng 4 khung giờ (400 câu)
├── ui/             # Cửa sổ PyQt6, cài đặt Rolling Pool, KDE System Tray & thông báo D-Bus
├── packaging/      # Bộ đóng gói AppImage độc lập và bản phát hành đầy đủ .tar.gz
├── training/       # Bộ Style Retraining Kit (chuẩn hóa, kiểm định dữ liệu & Colab Notebook)
├── docs/           # Tài liệu kiến trúc, hướng dẫn sử dụng, đóng gói và fine-tune
└── tests/          # Unit test
```

## Tài liệu chi tiết

- [Hướng dẫn sử dụng, cài đặt KDE & đóng gói](docs/usage.md)
- [Kiến trúc hệ thống](docs/architecture.md)
- [Tiêu chuẩn chọn & lọc dữ liệu huấn luyện](docs/dataset_guide.md)
- [Hướng dẫn fine-tune model mới trên Google Colab](docs/colab_training_guide.md)

## Giấy phép

Phát hành theo giấy phép **GNU General Public License v3.0 (GPL-3.0)** — xem chi tiết tại [LICENSE](LICENSE).
