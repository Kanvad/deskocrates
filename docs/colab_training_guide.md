# Hướng dẫn Fine-tune SFT Tinh tuyển + DPO On-policy trên Google Colab Pro

Quy trình 5 bước giúp nâng trần chất lượng cho **`Gemma-2-2B-IT`** (xuất GGUF **`Q5_K_M` ~1.92 GB < 2 GB** hoặc **`Q4_K_M` ~1.63 GB**) chạy 100% offline trên CPU qua `bin/llama-completion`, **không cần API ngoài** (chấm lọc bằng giám khảo `Gemma-3-12B/27B` trực tiếp trên Colab Pro).

---

## Bước 1 — Lọc SFT tinh tuyển & đồng bộ `topic_hint`

1. *(Khuyến nghị trên Colab Pro, không cần API)* Mở `training/colab_judge_curate.ipynb`, đặt `MODE = "sft_score"`, chọn giám khảo `unsloth/gemma-3-12b-it-unsloth-bnb-4bit` (~9 GB VRAM trên L4/T4) hoặc `unsloth/gemma-3-27b-it-unsloth-bnb-4bit` (~17 GB VRAM trên L4/A100). Chấm toàn bộ `train_clean.jsonl` + `val.jsonl` để lấy `sft_judge_scores.jsonl`.
2. Trên máy local, chạy lọc xuống ~2.200 mẫu SFT tinh tuyển (áp trần từ khóa lặp `<= 2.5%`, rút ngắn độ dài trung vị xuống `16–22 từ`, gắn `topic_hint` khớp runtime cho ~70% lượt mở mạch):
   ```bash
   # Có điểm giám khảo từ Colab Pro:
   python3 training/curate_sft_dataset.py --scores path/to/sft_judge_scores.jsonl

   # Hoặc chạy lọc nhanh bằng heuristic nội bộ (offline hoàn toàn):
   python3 training/curate_sft_dataset.py

   # Kiểm định chặt trước khi upload:
   python3 training/validate_dataset.py --input training/data_generated/train_curated.jsonl --strict
   ```
3. Sinh sẵn 400 prompt kiểm thử cho Bước 3 (50% mở mạch kèm `topic_hint` + 50% nối mạch):
   ```bash
   python3 training/generate_onpolicy_prompts.py
   ```

---

## Bước 2 & 3 — Train SFT (`M_sft`) & sinh ~800 câu On-policy trên Colab Pro

1. Upload `train_curated.jsonl`, `val_curated.jsonl`, `onpolicy_prompts.jsonl` vào thư mục Google Drive `MyDrive/deskocrates_retrain`.
2. Mở `training/finetune_colab.ipynb` trên Colab Pro (`L4` hoặc `A100`), giữ `STAGE = "sft_and_sample"`:
   - Tự động dùng **`unsloth/gemma-2-2b-it` LoRA 16-bit (`bf16`)** trên L4/A100 (`LORA_R = 32`, `LORA_ALPHA = 64`, `NEFTUNE_NOISE_ALPHA = 5`, `EVAL_SAVE_STEPS = 25`), và tự lùi `4-bit` nếu chạy trên T4.
   - Lưu checkpoint tốt nhất vào `MyDrive/deskocrates_retrain/outputs_sft_best`.
   - Sinh trực tiếp **2 ứng viên / prompt** (~800 câu trong 2–4 phút GPU) theo đúng tham số runtime (`temp=0.72, top_p=0.88`) -> lưu `onpolicy_raw.jsonl` lên Google Drive.

---

## Bước 4 — Chấm lỗi thật & dựng `dpo_onpolicy.jsonl`

1. Mở `training/colab_judge_curate.ipynb`, đổi `MODE = "dpo_judge"` và chạy trên `onpolicy_raw.jsonl`. Giám khảo `Gemma-3-12B/27B` sẽ chấm từng cặp `[c1, c2]`, bắt lỗi thật (*ảo chữ, lạc khung giờ/gợi ý, nhạt, lặp ý*), chọn best-of-2 hoặc tự viết lại `chosen` sắc gọn -> xuất `onpolicy_judged.jsonl`.
2. Tải `onpolicy_judged.jsonl` về máy local và chạy lắp ráp (kiểm định qua `QualityGate`, loại rò `val_curated.jsonl`, trộn thêm 20% neo an toàn từ `dpo.jsonl`):
   ```bash
   python3 training/build_onpolicy_dpo.py --judged path/to/onpolicy_judged.jsonl
   ```
3. Upload `training/data_generated/dpo_onpolicy.jsonl` lên `MyDrive/deskocrates_retrain`.

---

## Bước 5 — Train DPO On-policy, xuất GGUF `< 2 GB` & Blind A/B Test

1. Mở lại `training/finetune_colab.ipynb`, đổi **`STAGE = "dpo_and_export"`**:
   - Nạp lại `outputs_sft_best` từ Google Drive.
   - Chạy DPO On-policy (`1 epoch`, `beta = 0.1`, `LR = 5e-6`).
   - Xuất đồng thời **`q5_k_m` (~1.92 GB < 2 GB)** và **`q4_k_m` (~1.63 GB)** sang Google Drive.
2. Tải tệp `.gguf` về máy local và chấm mù đối chứng trực tiếp trên CPU với model cũ:
   ```bash
   python3 training/benchmark_ab.py \
     --model-a dist/deskocrates.gguf \
     --model-b path/to/deskocrates-q5_k_m.gguf
   ```
   Mở `training/output/ab_benchmark/blind_review.md` để chấm cảm quan ẩn danh, sau đó đối chiếu `answer_key.json`.
3. Khi bản mới thắng rõ cả tỷ lệ `pass@1` lẫn độ duyên, đổi tên thành `deskocrates.gguf` và đặt cạnh `Deskocrates-x86_64.AppImage` (hoặc trong `~/.local/share/deskocrates/models/`). Ứng dụng tự nhận `model_fingerprint` mới và làm mới Rolling Pool.
