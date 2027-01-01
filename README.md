# Deskocrates

Ứng dụng thông báo định kỳ trên Linux (KDE Plasma) **100% offline và riêng tư**, tự động hiển thị những câu triết lý ngắn, hài hước kiểu tỉnh bơ bằng tiếng Việt theo đúng khung giờ trong ngày. Không cần nhập nội dung đầu vào, không cần API key hay server bên ngoài — chỉ cần cài chu kỳ (mặc định 30 phút) hoặc bấm nút để nhận câu mới trong **0ms**.

## Tính năng chính

- **Giọng điệu thay đổi theo 4 khung giờ thực tế:**
  - **Sáng (`05:00–11:00`):** Tỉnh táo, sắc sảo, nhịp nhanh.
  - **Trưa (`11:00–14:00`):** Lơ mơ, chậm nhịp, vô tri duyên dáng.
  - **Chiều (`14:00–18:00`):** Cạn pin, điềm tĩnh tự trào (*dry deadpan*).
  - **Tối (`18:00–05:00`):** Thả lỏng, dí dỏm thân mật, pha chút trầm lắng cuối ngày.
- **Chỉ 2 chế độ nguồn — 100% Offline:**
  - **`Offline Mạch`:** Dùng 100 mạch biên soạn sẵn (25 mạch × 4 khung giờ = 400 câu), 0ms, 0% CPU.
  - **`AI Nội bộ (GGUF)`:** Chạy trực tiếp tệp `.gguf` qua binary `bin/llama-completion` nhúng sẵn (`llama.cpp`), không cần Ollama hay kết nối mạng, tự xả 100% RAM sau khi sinh câu.
- **Kho câu dự trữ Rolling Pool (phản hồi 0ms):** Trữ sẵn 5 câu / khung giờ trong SQLite, tự nạp bù ở nền khi còn `< 2` câu (an toàn pin laptop: chỉ tự nạp khi cắm sạc AC hoặc pin `>= 30%`), giữ nguyên qua ngày mới và tự dọn câu quá **7 ngày**. Bấm tay hay hẹn giờ đều hiện tức thì **0ms**.
- **Đóng gói 2 dạng phát hành:** Bản gọn `.AppImage` (~50 MB) và **Bản đầy đủ `.tar.gz`** gồm `Deskocrates-x86_64.AppImage` + `deskocrates.gguf` (đặt rời để OS `mmap` trực tiếp) + `README.txt` + `SHA256SUMS.txt`.
- **Tự train phong cách riêng (Style Retraining Kit):** Thư mục `training/` kèm script chuẩn hóa/kiểm định dữ liệu và Notebook Google Colab Unsloth để bạn fine-tune model `.gguf` theo giọng điệu riêng và thay nóng vào ứng dụng.

## Yêu cầu hệ thống

- Linux desktop x86_64 có D-Bus Notifications (đã thử nghiệm trên KDE Plasma / Wayland)
- Nếu chạy từ mã nguồn: Python 3.10+, `PyQt6` và `dbus-python` (hoặc `notify-send`) — *không cần cài nếu chạy bản `.AppImage` hoặc `.tar.gz`*

## Bắt đầu nhanh

### Chạy từ mã nguồn

```bash
git clone https://github.com/Kanvad/deskocrates.git
cd deskocrates
./run.sh
```

### Đóng gói AppImage gọn & Bản đầy đủ `.tar.gz`

```bash
# Đóng gói bản gọn AppImage + bản đầy đủ .tar.gz kèm model GGUF
python3 packaging/appimage/build_appimage.py --bundle-tar --model-path training/deskocrates-q4_k_m.gguf

# Nếu đã có AppImage sẵn và chỉ muốn đóng gói lại .tar.gz với model .gguf mới train:
python3 packaging/appimage/build_appimage.py --bundle-only --model-path path/to/new-model.gguf
```

### Chạy kiểm thử

```bash
python3 -m unittest discover -s tests -v
```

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
├── docs/           # Tài liệu kiến trúc, hướng dẫn sử dụng và hướng dẫn fine-tune
└── tests/          # Unit test
```

## Tài liệu chi tiết

- [Hướng dẫn sử dụng & cài đặt KDE](docs/usage.md)
- [Kiến trúc hệ thống](docs/architecture.md)
- [Tiêu chuẩn chọn & lọc dữ liệu huấn luyện](docs/dataset_guide.md)
- [Hướng dẫn fine-tune model mới trên Google Colab](docs/colab_training_guide.md)

## Giấy phép

Phát hành theo giấy phép **GNU General Public License v3.0 (GPL-3.0)** — xem chi tiết tại [LICENSE](LICENSE).
