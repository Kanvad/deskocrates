# Hướng dẫn Fine-tune Model Nhẹ trên Google Colab

Hướng dẫn này giúp bạn tận dụng hạn mức GPU trên Google Colab để huấn luyện một model 1.5B–1.7B chuyên biệt, xuất sang GGUF (`Q4_K_M`, ~1.1 GB) và chạy offline ngay trên máy 7.6 GB RAM (không GPU rời) thông qua Ollama.

## 1. Chọn model gốc (Base Model)

Tùy ưu tiên tốc độ trên CPU hay độ giàu văn phong, dự án cung cấp 2 notebook sẵn sàng trên Colab:

- **Bản siêu nhẹ ưu tiên tốc độ & chất lượng tối đa (`training/finetune_qwen05b_colab.ipynb`):**
  - **`unsloth/Qwen2.5-0.5B-Instruct`** (~494M tham số) — chạy **Full Fine-Tuning (FP16/BF16)** + **DPO 1.200 cặp** → xuất **`q8_0` (~530 MB)**. Nhẹ hơn `Gemma 2 2.6B` hơn 3 lần, chạy rất nhanh trên CPU 2 nhân (`i5-7200U`) mà không mất độ sắc nét do nén 4-bit.
- **Bản tiêu chuẩn giàu sắc thái (`training/finetune_colab.ipynb`):**
  - **`unsloth/gemma-2-2b-it-bnb-4bit`** (~1.71 GB ở `q4_k_m`, văn phong mượt và sâu, phù hợp dùng trực tiếp hoặc làm model **Teacher** sinh dữ liệu chưng cất)
  - Hoặc **`unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit`** (~1.0 GB ở `q4_k_m`, cân bằng giữa tốc độ và chất lượng)

## 2. Chuẩn bị dữ liệu trước khi lên Colab

1. Đọc [dataset_guide.md](dataset_guide.md) để chuẩn bị tập `train_clean.jsonl` / `val.jsonl` (mục tiêu **5.000 dòng SFT sạch + 500 dòng Val**) và `dpo.jsonl` (**1.200 cặp** cho vòng DPO — đặc biệt quan trọng với model `0.5B`).
2. *(Tùy chọn vòng chưng cất mở rộng cho `0.5B`)*: Nếu sau khi benchmark bản `0.5B` thấy câu hơi lặp ý, dùng Teacher (`Gemma 2 2.6B`) sinh thô **7.500 câu** (1.500/khung giờ), lọc qua `validate_dataset.py` lấy đúng **5.000 câu sạch mới** rồi gộp thành **10.000 dòng SFT** (giữ nguyên **500 Val** và **1.200 DPO**).
3. Kiểm định dữ liệu trước khi upload:
   ```bash
   python3 training/validate_dataset.py --input path/to/train.jsonl --dedup-out path/to/train_clean.jsonl
   ```

## 3. Chạy trên Google Colab

1. Mở `training/finetune_qwen05b_colab.ipynb` (cho bản siêu nhẹ `0.5B`, Full SFT + DPO → `q8_0`) hoặc `training/finetune_colab.ipynb` (cho bản `Gemma 2 2B` QLoRA → `q4_k_m`) trên Google Colab.
2. Chọn Runtime có GPU (`T4` 16 GB trở lên; nếu có `L4` hoặc `A100` sẽ nhanh hơn).
3. Upload `train_clean.jsonl`, `val.jsonl` và `dpo.jsonl`.
4. Chạy tuần tự các cell:
   - Cài đặt Unsloth & thư viện huấn luyện.
   - Chạy **SFT** (Full Fine-Tuning ở FP16/BF16 với `Qwen2.5-0.5B`, hoặc QLoRA `r=16` với `Gemma 2 2B`) và tự giữ checkpoint có `eval_loss` tốt nhất trên `val.jsonl`.
   - Chạy **DPO (1 epoch, `beta=0.1`)** để model né hoàn toàn văn sáo rỗng và lỗi dịch ngượng.
   - Xuất sang định dạng GGUF (`q8_0` ~530 MB cho `0.5B`, hoặc `q4_k_m` ~1.7 GB cho `Gemma 2 2B`) và tải tệp `.gguf` về thư mục `training/`.

## 4. Nạp vào Ollama & Benchmark A/B trên máy cá nhân

**Với bản tiêu chuẩn (`Gemma 2 2B`):**

```bash
cd /home/rain/Desktop/deskocrates/training
ollama create deskocrates -f Modelfile
```

**Với bản siêu nhẹ (`Qwen2.5-0.5B q8_0` — nạp song song không ghi đè bản cũ):**

Đổi tên tệp tải về thành `deskocrates-05b-q8_0.gguf` đặt trong `training/`, sau đó chạy:

```bash
cd /home/rain/Desktop/deskocrates/training
ollama create deskocrates-05b -f Modelfile.qwen05b
```

**Chạy benchmark so sánh tốc độ & tỷ lệ qua `QualityGate` giữa 2 model:**

```bash
cd /home/rain/Desktop/deskocrates
python3 training/benchmark_ollama.py --models deskocrates deskocrates-05b
```

Kiểm tra nhanh một câu đơn lẻ:

```bash
ollama run deskocrates-05b "Khung giờ: afternoon (Giọng: cạn pin, điềm tĩnh tự trào). Thứ: Thứ Tư. Mở một mạch mới."
```

## 5. Kết nối với ứng dụng & tiết kiệm RAM

1. Mở ứng dụng `Deskocrates` -> `Cài đặt`.
2. Đổi Nguồn sinh câu sang **`Ollama Local (Hybrid)`**.
3. Điền:
   - URL: `http://127.0.0.1:11434`
   - Model: `deskocrates-05b` *(hoặc `deskocrates` nếu dùng bản Gemma 2 2B)*
   - `keep_alive`: `10s` *(hoặc `3m` nếu muốn bấm liên tiếp không phải load lại)*
4. Với `keep_alive: 10s`, Ollama chỉ nạp model trong vài giây để sinh câu rồi tự giải phóng toàn bộ RAM về 0 MB ngay sau đó. Nếu muốn Ollama tự chạy ngầm cùng máy tính (không phải mở terminal gõ `ollama serve`), bật service một lần bằng:
   ```bash
   sudo systemctl enable --now ollama
   ```
