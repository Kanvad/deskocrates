# Hướng dẫn Fine-tune Model Nhẹ trên Google Colab

Hướng dẫn này giúp bạn tận dụng hạn mức GPU trên Google Colab để huấn luyện một model nhẹ (`Gemma-2-2B` mặc định trong notebook, hoặc `Qwen2.5-1.5B` / `Qwen3-1.7B`), xuất sang GGUF (`Q4_K_M`, ~1.1–1.7 GB) và chạy offline ngay trên máy 7.6 GB RAM (không GPU rời) thông qua `llama.cpp` nội bộ hoặc Ollama.

## 1. Chọn model gốc (Base Model)

Notebook mặc định `training/finetune_colab.ipynb` cấu hình **`unsloth/gemma-2-2b-it-bnb-4bit`** (tiếng Việt mượt và giàu sắc thái; bắt buộc giữ `MERGE_SYSTEM_INTO_USER = True` vì chat template Gemma 2 không có role `system`).

Nếu muốn gọn nhẹ hơn (~1.1 GB `q4_k_m`), có thể đổi `BASE_MODEL` sang một trong hai lựa chọn sau (và đặt `MERGE_SYSTEM_INTO_USER = False`, đổi `INSTRUCTION_PART` / `RESPONSE_PART` sang ChatML Qwen):
- **`unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit`** (ổn định, nhanh, dễ xuất GGUF)
- **`unsloth/Qwen3-1.7B-unsloth-bnb-4bit`** (diễn đạt tự nhiên, cần tắt chế độ suy luận dài `/no_think` khi train và inference)

## 2. Chuẩn bị dữ liệu trước khi lên Colab

1. Đọc [dataset_guide.md](dataset_guide.md) để chuẩn bị tập `train.jsonl` / `val.jsonl` đạt mục tiêu 4.000–6.000 dòng SFT sạch (và tùy chọn `dpo.jsonl` gồm 800–1.500 cặp cho vòng DPO).
2. Kiểm định dữ liệu trước khi upload:
   ```bash
   python3 training/validate_dataset.py --input path/to/train.jsonl --dedup-out path/to/train_clean.jsonl
   ```

## 3. Chạy trên Google Colab

1. Mở tệp `training/finetune_colab.ipynb` trên Google Colab.
2. Chọn Runtime có GPU (`T4` 16 GB trở lên; nếu có `L4` hoặc `A100` sẽ nhanh hơn).
3. Upload `train_clean.jsonl`, `val.jsonl` (và `dpo.jsonl` nếu chạy vòng 2).
4. Chạy tuần tự các cell:
   - Cài đặt Unsloth & thư viện huấn luyện.
   - Chạy **SFT (QLoRA `r=16`, `lora_alpha=32`, 2–3 epochs)** và theo dõi `eval_loss` trên tập `val.jsonl` để dừng trước khi overfit.
   - *(Tùy chọn nhưng rất khuyến nghị)* Chạy thêm **DPO (1 epoch, `beta=0.1`)** để model né hoàn toàn văn sáo rỗng.
   - Xuất sang định dạng GGUF lượng tử hóa **`q4_k_m`** (~1.7 GB với Gemma-2-2B hoặc ~1.1 GB với Qwen 1.5B) và tải tệp `.gguf` về máy.

## 4. Nạp vào Ollama trên máy cá nhân

Đặt tệp `.gguf` đã tải (ví dụ `deskocrates-q4_k_m.gguf`) vào cùng thư mục với `training/Modelfile`, sau đó chạy:

```bash
cd /path/to/deskocrates/training
ollama create deskocrates -f Modelfile
```

Kiểm tra nhanh model mới (dùng đúng định dạng prompt trong `core/providers/base.py` và `training/Modelfile` với `num_ctx=512`, `num_predict=80`):

```bash
ollama run deskocrates "Khung giờ: Buổi chiều (afternoon).
Giọng điệu bắt buộc: Giọng cạn pin, điềm tĩnh tỉnh bơ (dry deadpan), tự trào nhẹ nhàng về việc tồn tại bằng quán tính, não chạy chế độ tiết kiệm điện và thương lượng với đồng hồ.
Ngày: Thứ Tư. Thời lượng ngồi máy: 180 phút.
Hãy mở một suy nghĩ mới đúng giọng khung giờ này."
```

## 5. Kết nối với ứng dụng & tiết kiệm RAM

1. Mở ứng dụng `Deskocrates` -> `Cài đặt`.
2. Đổi Nguồn sinh câu sang **`Ollama Local (Hybrid)`**.
3. Điền:
   - URL: `http://127.0.0.1:11434`
   - Model: `deskocrates`
   - `keep_alive`: `10s`
4. Với `keep_alive: 10s`, mỗi 30 phút Ollama chỉ nạp model (~1.4 GB RAM) trong khoảng 3–5 giây để sinh câu rồi tự giải phóng toàn bộ RAM về 0 MB ngay sau đó.
