# Deskocrates

[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)
[![CI](https://github.com/Kanvad/deskocrates/actions/workflows/ci.yml/badge.svg)](https://github.com/Kanvad/deskocrates/actions/workflows/ci.yml)

Ứng dụng thông báo định kỳ trên Linux (KDE Plasma) **100% offline và riêng tư**, tự động hiển thị những câu triết lý ngắn, hài hước kiểu tỉnh bơ bằng tiếng Việt theo đúng khung giờ trong ngày. Deskocrates được tạo ra như một người bạn đồng hành nhỏ gọn khi ngồi làm việc lâu trên Linux — thỉnh thoảng nhắc bạn ngẩng đầu mỉm cười mà không làm phiền bởi thông báo mạng, quảng cáo hay cloud AI. Không cần nhập nội dung đầu vào, không cần API key hay server bên ngoài — chỉ cần cài chu kỳ (mặc định 30 phút) hoặc bấm nút để nhận câu mới trong **0ms**.

![Giao diện Deskocrates trên Breeze Dark, Breeze Light và thông báo KDE Plasma](docs/assets/demo.png)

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
- **Tối giản & tự thích ứng KDE Plasma:** Giao diện PyQt6 tự động đồng bộ `QPalette` theo Breeze Dark / Light (đổi theme nóng không cần khởi động lại), thẻ trích dẫn nổi bật với màu nhấn dịu theo 4 khung giờ, tìm kiếm nhanh & tủ câu đã lưu, Cài đặt chia 2 tab trực quan, **Hoãn thông báo (Snooze)** ngay từ khay hệ thống, phím tắt đầy đủ và thông báo gốc qua D-Bus kèm hint `desktop-entry` (thuần văn bản, không nút bấm gây rối; dự phòng `notify-send`).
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

> **Quan trọng — Xác minh checksum trước khi chạy:** Luôn chạy `sha256sum -c SHA256SUMS.txt` và đảm bảo mọi tệp (`.AppImage` và `.gguf`) đều báo `OK` trước khi cấp quyền thực thi (`chmod +x`). Nếu thấy báo lỗi hoặc `FAILED`, hãy tải lại gói phát hành để tránh tệp hỏng hoặc bị thay đổi ngoài ý muốn.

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
├── ui/             # Hệ thống theme palette-aware, cửa sổ PyQt6, widgets, Cài đặt 2 tab, System Tray & D-Bus
├── packaging/      # Bộ đóng gói AppImage độc lập và bản phát hành đầy đủ .tar.gz
├── training/       # Bộ Style Retraining Kit (chuẩn hóa, kiểm định dữ liệu & Colab Notebook)
├── docs/           # Tài liệu kiến trúc, hướng dẫn sử dụng, đóng gói, fine-tune & hình minh họa
└── tests/          # Unit test
```

## Tài liệu chi tiết

- [Hướng dẫn sử dụng, cài đặt KDE & đóng gói](docs/usage.md)
- [Kiến trúc hệ thống](docs/architecture.md)
- [Tiêu chuẩn chọn & lọc dữ liệu huấn luyện](docs/dataset_guide.md)
- [Hướng dẫn fine-tune model mới trên Google Colab](docs/colab_training_guide.md)

## Giấy phép

Phát hành theo giấy phép **GNU General Public License v3.0 (GPL-3.0)** — xem chi tiết tại [LICENSE](LICENSE).
