# Deskocrates

Ứng dụng thông báo định kỳ trên Linux (KDE Plasma) tự động hiển thị những câu triết lý ngắn, hài hước bằng tiếng Việt theo đúng khung giờ trong ngày. Không cần nhập nội dung đầu vào — chỉ cần cài chu kỳ (mặc định 30 phút) hoặc bấm nút để nhận câu mới.

## Tính năng chính

- **Giọng điệu thay đổi theo 5 khung giờ:** Sáng sắc sảo nhịp nhanh, Trưa lơ mơ buồn ngủ, Chiều cạn pin tự trào, Tối thả lỏng dí dỏm, Khuya trầm lắng rồi bẻ lái cuối câu.
- **Các câu liên kết thành mạch:** Thay vì chọn câu rời rạc, ứng dụng đi theo từng mạch suy tư (3–4 nhịp) hoặc truyền lịch sử gần nhất cho AI để câu sau nối ý câu trước.
- **Chạy ngay hoàn toàn Offline:** Đi kèm kho mạch biên soạn sẵn và bộ lọc chống trùng lặp, không cần API key hay kết nối mạng.
- **Nhúng sẵn AI GGUF nội bộ (không cần Ollama):** Đóng kèm binary `llama.cpp` mỏng tối ưu CPU (`bin/llama-completion`), lưu KV Cache trên RAM `tmpfs`, tự sinh trước ngầm 1 câu (`Prefetch`) để phản hồi tức thì 0ms và xả sạch 100% RAM model sau khi sinh câu. Vẫn hỗ trợ tùy chọn Ollama hoặc API chuẩn OpenAI-compatible.
- **Đóng gói 1 file AppImage độc lập:** Kèm bộ công cụ tạo `Deskocrates-x86_64.AppImage` tự chứa Python, PyQt6, D-Bus và `llama.cpp`.
- **Tối giản và ổn định trên KDE Plasma:** Giao diện PyQt6 thuần chữ (không emoji; icon System Tray vẽ trực tiếp trong bộ nhớ, bản AppImage kèm icon `deskocrates.svg`/PNG cho desktop integration), thu gọn xuống System Tray và gửi thông báo gốc qua D-Bus (`org.freedesktop.Notifications`, dự phòng `notify-send`).

## Yêu cầu hệ thống

- Linux desktop có D-Bus Notifications (đã thử nghiệm trên KDE Plasma / Wayland)
- Python 3.10+
- `PyQt6` và `dbus-python` (hoặc `notify-send`) — *không cần cài nếu chạy bản `.AppImage`*
- *(Tùy chọn)* Tệp model `.gguf` đặt cạnh `Deskocrates-x86_64.AppImage` hoặc trong `~/.local/share/deskocrates/models/` nếu muốn dùng AI GGUF nội bộ

## Bắt đầu nhanh

```bash
git clone https://github.com/Kanvad/deskocrates.git
cd deskocrates
./run.sh
```

Để đóng gói thành 1 file **AppImage** hoàn chỉnh (đã nhúng sẵn `bin/llama-completion`, không cần chạy `ollama serve`):

```bash
python3 packaging/appimage/build_appimage.py --link-model
./dist/Deskocrates-x86_64.AppImage
```

Hoặc chạy trực tiếp bằng Python:

```bash
python3 app.py
```

Để chạy kiểm thử:

```bash
python3 -m unittest discover -s tests -v
```

## Cấu trúc dự án

```text
deskocrates/
├── app.py          # Điểm khởi chạy ứng dụng desktop
├── run.sh          # Script chạy nhanh
├── core/           # Bộ máy sinh câu theo mạch, ngữ cảnh, bộ lọc và AI providers
├── data/           # Kho mạch triết lý tiếng Việt offline
├── ui/             # Cửa sổ PyQt6, KDE System Tray và gửi thông báo hệ thống
├── training/       # Công cụ chuẩn hóa/kiểm định dữ liệu và Notebook Colab fine-tune
├── docs/           # Tài liệu kiến trúc, hướng dẫn dùng và hướng dẫn huấn luyện model
└── tests/          # Unit test
```

## Tài liệu chi tiết

- [Hướng dẫn sử dụng & cài đặt KDE](docs/usage.md)
- [Kiến trúc hệ thống](docs/architecture.md)
- [Tiêu chuẩn chọn & lọc dữ liệu huấn luyện](docs/dataset_guide.md)
- [Hướng dẫn fine-tune model nhẹ trên Google Colab](docs/colab_training_guide.md)

## Giấy phép

Phát hành theo giấy phép **GNU General Public License v3.0 (GPL-3.0)** — xem chi tiết tại [LICENSE](LICENSE).
