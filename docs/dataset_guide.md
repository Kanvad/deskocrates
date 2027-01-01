# Tiêu chuẩn Chọn và Lọc Dữ liệu Huấn luyện

Tài liệu này quy định quy mô, cơ cấu và tiêu chuẩn lọc dữ liệu để fine-tune một model nhẹ (1.5B–2.6B tham số, mặc định `Gemma-2-2B`) chuyên sinh câu triết lý hài hước tiếng Việt theo **4 khung giờ** — khớp 100% với prompt runtime của Deskocrates và kiến trúc Rolling Pool.

## 1. Quy mô dữ liệu tối ưu

Yếu tố quyết định độ phong phú và độ "duyên" của model nằm ở **độ phủ chủ đề + độ sạch của mẫu**, không phải nhồi hàng chục nghìn dòng lặp mô-típ:

| Giai đoạn | Quy mô khuyến nghị | Mục đích |
| :--- | :--- | :--- |
| **Tối thiểu để dùng được** | 2.400 – 3.000 dòng SFT | Đủ phân biệt 4 giọng điệu và nối mạch cơ bản |
| **Mức lý tưởng (Khuyến nghị)** | **4.000 – 6.000 dòng SFT sạch** | Phủ đều 4 khung giờ × 50+ chủ đề × 6 kỹ thuật hài, đủ phong phú dài hạn mà không học vẹt |
| **Tầng chống sáo rỗng (Tùy chọn)** | **+ 800 – 1.500 cặp DPO** | Cặp `(chosen, rejected)` dạy model nhỏ tránh tuyệt đối câu đạo lý rập khuôn và văn dịch máy |

> Tránh tự sinh ồ ạt trên 20.000 dòng thiếu kiểm soát: mẫu sinh đại trà thường lặp cấu trúc mở câu khiến model trở nên đơn điệu.

## 2. Cơ cấu phân bổ cho tập ~5.000 dòng SFT

1. **Cân bằng 4 khung giờ × 4 giọng điệu (25% mỗi khung giờ, ~1.250 dòng/khung giờ):**
   - `morning` (`05:00–11:00`): tỉnh táo, sắc sảo, nhịp nhanh, châm biếm nhẹ.
   - `noon` (`11:00–14:00`): lơ mơ, chậm nhịp, vô tri duyên dáng.
   - `afternoon` (`14:00–18:00`): cạn pin, điềm tĩnh kiểu chịu trận (*dry deadpan*), tự trào nhẹ nhàng.
   - `evening` (`18:00–05:00`): thả lỏng, dí dỏm thân mật, pha chút trầm lắng cuối ngày.
2. **Định dạng prompt độc lập ngày/phiên (Stateless Prompt):**
   - Không đưa `Ngày:` (thứ trong tuần) hay `Thời lượng ngồi máy:` vào prompt để các câu được sinh sẵn trong Rolling Pool (lưu tối đa 7 ngày) không bao giờ nói lệch ngày và đạt tỷ lệ tái sử dụng KV cache cao nhất.
   - Lượt nối mạch truyền đúng **1 câu gần nhất cùng khung giờ** (`max_recent=1`), khớp hoàn toàn giữa `training/prepare_dataset.py` và `core/providers/base.py`.
3. **Cân bằng loại lượt & độ đa dạng nhịp câu:**
   - **Mở mạch (Opening) & Nối mạch (Continuation):** Chiếm tỷ trọng chủ đạo để khớp sát cách Rolling Pool vận hành (`refill_pool_slot` luôn nối mạch trong cùng khung giờ với `max_recent=1`).
   - **Đa dạng nhịp câu:** Kết hợp cả **câu ngắn sắc sảo (12–22 từ)** lẫn **dạng 2 câu ngắn (dựng bối cảnh + bẻ lái)** thay vì 100% câu ghép dài 30 từ.
4. **Ma trận chủ đề × kỹ thuật hài:**
   - Phủ tối thiểu **50 chủ đề đời thường** (cà phê, tab trình duyệt, deadline, cơn buồn ngủ, danh sách việc cần làm, sự trì hoãn, tiếng bàn phím, mưa nắng, chiếc ghế, trí nhớ ngắn hạn, cơm trưa, thông báo điện thoại, lời hứa ngủ sớm...).
   - Kết hợp **6 kỹ thuật hài triết lý**: nghịch lý logic, nghiêm túc hóa chuyện nhỏ, đảo ngược nhân quả, tự trào điềm tĩnh, đối chiếu triết học với đời thường, bẻ lái cuối câu.

## 3. Những nguồn dữ liệu cần tránh

- **Không cào bừa web châm ngôn / câu nói truyền động lực:** Phần lớn thuộc dạng giáo điều sáo rỗng (*"Thất bại là mẹ thành công"*, *"Hãy cố gắng hết mình"*) hoặc dịch word-by-word từ tiếng Anh.
- **Không dùng câu quá dài:** Thông báo desktop chỉ đọc lướt trong 3 giây; mẫu dài trên 45 từ sẽ bị cắt cụt hoặc loãng nhịp hài.
- **Không nhắc cứng thứ trong tuần hoặc mốc giờ quá hẹp** (ví dụ "Thứ Hai", "1 giờ sáng") trong các câu phổ quát vì câu trong Rolling Pool có thể hiển thị vào bất kỳ ngày nào trong tuần.

## 4. Quy trình chuẩn hóa & kiểm định tự động

1. Xuất tập hạt giống từ 100 mạch chuẩn (400 câu gốc + 100 mẫu chuyển khung giờ, chia tách train/val theo nhóm mạch đảm bảo **0% leakage**):
   ```bash
   python3 training/prepare_dataset.py --arcs data/arcs_vi.json --out-dir training/data_generated
   ```
2. Nếu nâng cấp từ dữ liệu cũ (5 khung giờ hoặc có `Ngày:` / mốc giờ cố định), chạy bước migrate trước:
   ```bash
   python3 training/migrate_dataset.py --backup
   ```
3. Sau khi mở rộng thêm dữ liệu vào file JSONL (theo cùng định dạng `messages` ChatML), chạy kiểm định chất lượng:
   ```bash
   python3 training/validate_dataset.py --input training/data_generated/train_clean.jsonl --strict
   ```
   Script tự động kiểm tra và báo cáo:
   - Độ dài chuẩn (10–45 từ, 1–2 câu), dấu kết câu, tỷ lệ tiếng Việt.
   - Không dính từ khóa sáo rỗng, câu khẩu hiệu, hoặc emoji.
   - **Không nhắc thứ trong tuần hoặc mốc giờ đồng hồ cố định** (chặn cả lúc kiểm định lẫn ở runtime `QualityGate`).
   - **Không dính prompt cũ** (`Ngày:`, `Thời lượng ngồi máy:`, `late_night`, `>1` câu lịch sử).
   - Phân bổ đều 4 khung giờ (`25%` mỗi khung giờ) và thống kê tỷ lệ câu ngắn / 2 câu.
   - Đa dạng cấu trúc mở câu (không để quá 2% mẫu trùng cụm 3 từ đầu tiên trên tập lớn).
   - Khử trùng lặp gần (*near-deduplication* bằng n-gram Jaccard similarity).
