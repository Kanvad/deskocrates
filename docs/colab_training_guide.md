# Hướng dẫn Fine-tune Model Mới trên Google Colab (Style Retraining Kit)

Hướng dẫn này giúp bạn tự huấn luyện (hoặc huấn luyện lại theo phong cách riêng) một model nhẹ (`Gemma-2-2B` mặc định trong notebook, hoặc `Qwen2.5-1.5B` / `Qwen3-1.7B`), xuất sang **GGUF (`Q4_K_M`, ~1.1–1.6 GB)** và lắp trực tiếp vào Deskocrates chạy 100% offline qua `bin/llama-completion` nhúng sẵn.

## 1. Chọn model gốc (Base Model)

Notebook mặc định `training/finetune_colab.ipynb` cấu hình **`unsloth/gemma-2-2b-it-bnb-4bit`** (tiếng Việt mượt và giàu sắc thái; bắt buộc giữ `MERGE_SYSTEM_INTO_USER = True` vì chat template Gemma 2 không có role `system`, hệ thống sẽ gộp `SYSTEM_PROMPT + "\n\n" + user_turn` khớp 100% từng ký tự với `build_prompt()` ở runtime).

Nếu muốn gọn nhẹ hơn (~1.1 GB `q4_k_m`), có thể đổi `BASE_MODEL` sang một trong hai lựa chọn sau (và đặt `MERGE_SYSTEM_INTO_USER = False`, đổi `INSTRUCTION_PART` / `RESPONSE_PART` sang ChatML Qwen):
- **`unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit`** (ổn định, nhanh, dễ xuất GGUF)
- **`unsloth/Qwen3-1.7B-unsloth-bnb-4bit`** (diễn đạt tự nhiên, cần tắt chế độ suy luận dài `/no_think` khi train và inference)

## 2. Chuẩn bị dữ liệu cho 4 khung giờ

1. Đọc [dataset_guide.md](dataset_guide.md) để chuẩn bị tập `train.jsonl` / `val.jsonl` cho 4 khung giờ (`morning`, `noon`, `afternoon`, `evening`) không chứa `Ngày:` hay `Thời lượng ngồi máy:`, mục tiêu 4.000–6.000 dòng SFT sạch (và tùy chọn `dpo.jsonl` gồm 800–1.500 cặp cho vòng DPO).
2. Sinh tập hạt giống & kiểm định dữ liệu trước khi upload:
   ```bash
   python3 training/prepare_dataset.py --arcs data/arcs_vi.json --out-dir training/data_generated
   python3 training/validate_dataset.py --input path/to/train.jsonl --dedup-out path/to/train_clean.jsonl --strict
   ```

## 3. Chạy huấn luyện trên Google Colab

1. Mở tệp `training/finetune_colab.ipynb` trên Google Colab.
2. Chọn Runtime có GPU (`T4` 16 GB trở lên; nếu có `L4` hoặc `A100` sẽ nhanh hơn).
3. Upload `train_clean.jsonl`, `val.jsonl` (và `dpo.jsonl` nếu chạy vòng 2).
4. Chạy tuần tự các cell:
   - Cài đặt Unsloth & thư viện huấn luyện.
   - Chạy **SFT (QLoRA `r=16`, `lora_alpha=32`, `NUM_EPOCHS = 2`, `TRAIN_ON_RESPONSES_ONLY = True`)** và theo dõi `eval_loss` trên `val.jsonl` để tự chọn checkpoint tốt nhất.
   - *(Tùy chọn nhưng rất khuyến nghị)* Chạy thêm **DPO (1 epoch, `beta=0.1`)** để model né hoàn toàn văn sáo rỗng.
   - Chạy cell 8 để kiểm tra nhanh giọng điệu ở cả 4 khung giờ theo đúng prompt runtime.
   - Chạy cell 9 để xuất ra tệp **GGUF `q4_k_m`** (~1.6 GB với Gemma-2-2B) và tải tệp `.gguf` về máy.

## 4. Lắp model mới vào Deskocrates (Thay nóng không cần cài thêm phần mềm)

### Cách 1 — Dùng ngay với AppImage hoặc gói đầy đủ `.tar.gz`

1. Đổi tên tệp đã tải thành `deskocrates.gguf`.
2. Đặt tệp vào một trong hai vị trí:
   - **Cùng thư mục** với `Deskocrates-x86_64.AppImage` (nếu dùng gói `.tar.gz`, chỉ cần ghi đè tệp `deskocrates.gguf` cũ).
   - Hoặc `~/.local/share/deskocrates/models/deskocrates.gguf`.
3. Mở Deskocrates -> chọn nguồn **`AI Nội bộ (GGUF)`**.
   - Ứng dụng tự tính `model_fingerprint` mới, tự dọn kho câu cũ trong `quote_pool` và bắt đầu nạp câu mới ở nền.
   - Bạn có thể vào `Cài đặt -> Kho câu AI dự trữ` rồi bấm **`Nạp kho câu AI ngay`** để nạp trước cho cả 4 khung giờ.

### Cách 2 — Đóng gói lại thành bản phát hành đầy đủ `.tar.gz` để chia sẻ

Đặt tệp `.gguf` mới vào `training/deskocrates-q4_k_m.gguf` (hoặc truyền đường dẫn qua `--model-path`):

```bash
# Build mới hoàn toàn cả AppImage + bản đầy đủ .tar.gz
python3 packaging/appimage/build_appimage.py --bundle-tar --model-path training/deskocrates-q4_k_m.gguf

# Hoặc đóng gói lại chỉ riêng file .tar.gz nếu đã có dist/Deskocrates-x86_64.AppImage
python3 packaging/appimage/build_appimage.py --bundle-only --model-path training/deskocrates-q4_k_m.gguf
```

Lưu ý: Không nén tệp `.gguf` vào bên trong SquashFS của `.AppImage`. Việc để `deskocrates.gguf` nằm rời cạnh `.AppImage` trong gói `.tar.gz` giúp Linux `mmap()` trực tiếp vào RAM nhanh hơn, không tốn RAM giải nén FUSE và giúp người dùng dễ dàng thay model tự train.
