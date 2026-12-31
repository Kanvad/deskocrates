# Tiêu chuẩn Chọn và Lọc Dữ liệu Huấn luyện

Tài liệu này quy định quy mô, cơ cấu và tiêu chuẩn lọc dữ liệu để fine-tune một model nhẹ (1.5B–1.7B tham số) chuyên sinh câu triết lý hài hước tiếng Việt theo khung giờ.

## 1. Quy mô dữ liệu tối ưu

Khi thời gian huấn luyện trên Google Colab không phải nút thắt, yếu tố quyết định độ phong phú và độ "duyên" của model nằm ở **độ phủ chủ đề + độ sạch của mẫu**, không phải nhồi hàng chục nghìn dòng lặp mô-típ:

| Giai đoạn | Quy mô khuyến nghị | Mục đích |
| :--- | :--- | :--- |
| **Tối thiểu để dùng được** | 2.500 – 3.000 dòng SFT | Đủ phân biệt 5 giọng điệu và nối mạch cơ bản |
| **Mức lý tưởng (Khuyến nghị)** | **4.000 – 6.000 dòng SFT sạch** | Phủ đều 5 khung giờ × 50+ chủ đề × 6 kỹ thuật hài, đủ phong phú dài hạn mà không học vẹt |
| **Tầng chống sáo rỗng (Tùy chọn)** | **+ 800 – 1.500 cặp DPO** | Cặp `(chosen, rejected)` dạy model nhỏ tránh tuyệt đối câu đạo lý rập khuôn và văn dịch máy |

> Tránh tự sinh ồ ạt trên 20.000 dòng thiếu kiểm soát: mẫu sinh đại trà thường lặp cấu trúc mở câu khiến model trở nên đơn điệu.

## 2. Cơ cấu phân bổ cho tập ~5.000 dòng SFT

1. **Cân bằng 5 khung giờ × 5 giọng điệu (20% mỗi khung giờ, ~1.000 dòng/khung giờ):**
   - `morning`: tỉnh táo, sắc sảo, nhịp nhanh, châm biếm nhẹ.
   - `noon`: lơ mơ, chậm nhịp, vô tri duyên dáng.
   - `afternoon`: cạn pin, điềm tĩnh kiểu chịu trận (dry deadpan), tự trào.
   - `evening`: thả lỏng, dí dỏm thân mật, phân vân.
   - `late_night`: trầm lắng, sâu sắc bất ngờ rồi bẻ lái hóm hỉnh cuối câu.
2. **Cân bằng 3 loại lượt:**
   - **35% Mở mạch (Turn 1):** Chỉ nhận ngữ cảnh `[khung giờ, giọng điệu, thứ, thời lượng ngồi máy]`.
   - **45% Nối mạch (Turn 2–4):** Kèm 1–3 câu trước đó trong cùng khung giờ để model học cách bám tiếp ẩn dụ và đẩy ý lên.
   - **20% Chuyển khung giờ (Transition):** Câu trước ở khung giờ cũ, câu đích chuyển sang giọng điệu của khung giờ mới.
3. **Ma trận chủ đề × kỹ thuật hài:**
   - Phủ tối thiểu **50 chủ đề đời thường** (cà phê, tab trình duyệt, deadline, cơn buồn ngủ, danh sách việc cần làm, sự trì hoãn, tiếng bàn phím, mưa nắng, chiếc ghế, trí nhớ ngắn hạn, cơm trưa, thông báo điện thoại, lời hứa ngủ sớm, dự định lúc 1 giờ sáng...).
   - Kết hợp **6 kỹ thuật hài triết lý**: nghịch lý logic, nghiêm túc hóa chuyện nhỏ, đảo ngược nhân quả, tự trào điềm tĩnh, đối chiếu triết học với đời thường, bẻ lái cuối câu.

## 3. Những nguồn dữ liệu cần tránh

- **Không cào bừa web châm ngôn / câu nói truyền động lực:** Phần lớn thuộc dạng giáo điều sáo rỗng (*"Thất bại là mẹ thành công"*, *"Hãy cố gắng hết mình"*) hoặc dịch word-by-word từ tiếng Anh.
- **Không dùng câu quá dài:** Thông báo desktop chỉ đọc lướt trong 3 giây; mẫu dài trên 45 từ sẽ bị cắt cụt hoặc loãng nhịp hài.

## 4. Quy trình chuẩn hóa & kiểm định tự động

1. Xuất tập hạt giống từ kho mạch chuẩn:
   ```bash
   python3 training/prepare_dataset.py --arcs data/arcs_vi.json --out-dir training/data_generated
   ```
2. Sau khi bạn mở rộng thêm dữ liệu vào file JSONL (theo cùng định dạng `messages` ChatML), chạy kiểm định chất lượng 4 tầng:
   ```bash
   python3 training/validate_dataset.py --input training/data_generated/train.jsonl --strict
   ```
   Script sẽ tự động kiểm tra và báo cáo:
   - Độ dài chuẩn (10–45 từ, 1–2 câu).
   - Không dính từ khóa sáo rỗng, câu khẩu hiệu, hoặc emoji.
   - Phân bổ đều 5 khung giờ.
   - Đa dạng cấu trúc mở câu (không để quá 2% mẫu trùng cụm 3 từ đầu tiên trên tập lớn).
   - Khử trùng lặp gần (near-deduplication bằng n-gram Jaccard similarity).
