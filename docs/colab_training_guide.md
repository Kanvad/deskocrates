# Hướng dẫn Fine-tune Model Mới trên Google Colab (Style Retraining Kit)

Hướng dẫn này giúp bạn tự huấn luyện (hoặc huấn luyện lại theo phong cách riêng) một model nhẹ (mặc định **`Gemma-2-2B-IT`**, có thể đổi sang `Gemma-3` hoặc `Qwen`), xuất sang **GGUF** (`Q5_K_M` ~1.8 GB hoặc `Q4_K_M` ~1.6 GB với bản 2B) và lắp trực tiếp vào Deskocrates chạy 100% offline qua `bin/llama-completion`.

## 1. Chọn model gốc (Base Model)

Notebook `training/finetune_colab.ipynb` tự động chọn **`unsloth/gemma-2-2b-it-bnb-4bit`** (QLoRA 4-bit trên GPU `T4`) hoặc **`unsloth/gemma-2-2b-it`** (LoRA `bf16` trên GPU `L4`/`A100`). Giữ `MERGE_SYSTEM_INTO_USER = True` với dòng Gemma để gộp `SYSTEM_PROMPT + "\n\n" + user_turn` khớp 100% với `build_prompt()` ở runtime.

Các lựa chọn thay thế khác:
- **`unsloth/gemma-3-1b-it-qat-unsloth-bnb-4bit`**: rất gọn nhẹ (~0.8 GB `q4_k_m`).
- **`unsloth/gemma-3-4b-it-qat-unsloth-bnb-4bit`**: mạnh về sắc thái tiếng Việt (~2.4 GB `q4_k_m`, cần máy dư RAM hơn).
- **`unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit`** / **`unsloth/Qwen3-1.7B-unsloth-bnb-4bit`**: đặt `MERGE_SYSTEM_INTO_USER = False` và đổi `INSTRUCTION_PART` / `RESPONSE_PART` sang ChatML Qwen.

## 2. Chuẩn bị dữ liệu cho 4 khung giờ

1. Đọc [dataset_guide.md](dataset_guide.md) để chuẩn bị `train_clean.jsonl`, `val.jsonl` (và tùy chọn `dpo.jsonl`) cho 4 khung giờ (`morning`, `noon`, `afternoon`, `evening`).
2. Sinh tập hạt giống & kiểm định dữ liệu trước khi upload:
   ```bash
   python3 training/prepare_dataset.py --arcs data/arcs_vi.json --out-dir training/data_generated
   python3 training/validate_dataset.py --input path/to/train.jsonl --dedup-out path/to/train_clean.jsonl --strict
   ```
3. *(Tùy chọn)* Tinh lọc tập SFT ngắn gọn hơn, áp trần từ khóa lặp và đồng bộ gợi ý chủ đề `topic_hint` với runtime:
   ```bash
   python3 training/curate_sft_dataset.py
   ```

## 3. Chạy huấn luyện 1 lượt trên Google Colab (Mặc định)

1. Mở `training/finetune_colab.ipynb` trên Google Colab (GPU `T4` 16 GB trở lên; `L4`/`A100` sẽ tự dùng `bf16` nhanh hơn).
2. Giữ mặc định `STAGE = "all_in_one"`, upload `train_clean.jsonl`, `val.jsonl` (và `dpo.jsonl` nếu muốn chạy vòng 2 DPO).
3. Chạy tuần tự các cell:
   - **SFT** (`TRAIN_ON_RESPONSES_ONLY = True`, lưu checkpoint `eval_loss` tốt nhất).
   - **DPO** (tự động chạy nếu có `dpo.jsonl`, bỏ qua nếu không upload).
   - **Kiểm tra nhanh** 4 khung giờ theo đúng tham số runtime (`temp=0.72, top_p=0.88`).
   - **Xuất GGUF** (`GGUF_QUANT = "q5_k_m"` hoặc `"q4_k_m"`) và tải tệp `.gguf` về máy.

## 4. (Nâng cao / Tùy chọn) Quy trình 2 giai đoạn với DPO On-policy

Nếu muốn giảm tối đa lỗi thực tế của chính model sau SFT (không cần API ngoài):

1. *(Tùy chọn)* Dùng `training/colab_judge_curate.ipynb` (`MODE = "sft_score"`) để chấm điểm tập SFT rồi chạy `python3 training/curate_sft_dataset.py --scores sft_judge_scores.jsonl`.
2. Tạo bộ prompt kiểm thử: `python3 training/generate_onpolicy_prompts.py`.
3. Chạy `training/finetune_colab.ipynb` với `STAGE = "sft_and_sample"` (nên bật `USE_GOOGLE_DRIVE = True`) để lưu `outputs_sft_best` và xuất `onpolicy_raw.jsonl`.
4. Chạy `training/colab_judge_curate.ipynb` (`MODE = "dpo_judge"`) -> tải `onpolicy_judged.jsonl` về local và lắp ráp:
   ```bash
   python3 training/build_onpolicy_dpo.py --judged path/to/onpolicy_judged.jsonl
   ```
5. Chạy lại `training/finetune_colab.ipynb` với `STAGE = "dpo_and_export"` trên `dpo_onpolicy.jsonl`, sau đó so sánh mù trực tiếp trên máy local bằng:
   ```bash
   python3 training/benchmark_ab.py --model-a dist/deskocrates.gguf --model-b path/to/new.gguf
   ```

## 5. Lắp model mới vào Deskocrates (Thay nóng)

1. Đổi tên tệp `.gguf` thành `deskocrates.gguf`.
2. Đặt tệp **cùng thư mục** với `Deskocrates-x86_64.AppImage` (hoặc chọn trực tiếp trong `Cài đặt -> AI Nội bộ (GGUF)`).
3. Mở Deskocrates: ứng dụng tự tính `model_fingerprint` mới, dọn kho câu cũ và nạp Rolling Pool mới ở nền.

Lưu ý: Không nén tệp `.gguf` vào bên trong SquashFS của `.AppImage` để Linux `mmap()` trực tiếp vào RAM nhanh hơn và dễ cập nhật model độc lập.
