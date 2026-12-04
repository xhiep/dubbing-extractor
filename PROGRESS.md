# Tiến độ thực thi prompt_thuc_thi.md

> NHÁNH GIT:
> - Phần A, B, C → làm trên nhánh `feature/ai-translate-timeline-rework`
> - Phần D (dọn UI chết) → nhánh riêng `chore/cleanup-dead-ui`, KHÔNG gộp chung với A/B/C
> - Account/phiên mới: LUÔN `git checkout <đúng nhánh>` + `git pull` TRƯỚC khi đọc tiếp file này
> - KHÔNG merge `feature/ai-translate-timeline-rework` vào `main` cho tới khi A, B, C đều DONE và pass hết mục "Test end-to-end cuối cùng" bên dưới

> Quy tắc dùng file này:
> - Cuối MỖI phiên code (nhất là khi sắp hết token), BẮT BUỘC cập nhật file này trước khi dừng.
> - Phiên mới (account khác): đọc file này + prompt_thuc_thi.md trước, rồi tiếp tục đúng "Bước tiếp theo" — KHÔNG code lại từ đầu, KHÔNG bỏ qua phần đã đánh dấu DONE.
> - Mỗi bước nhỏ xong + test pass → commit git ngay (message nêu rõ phần nào), không gộp nhiều việc vào 1 commit lớn.

## Trạng thái tổng quan
- [ ] A. translator.py — tách câu + timing thật + dấu câu cuối
- [ ] B. audio_dubber.py — tắt auto tăng tốc TTS
- [ ] C. qt_app.py — điểm dừng review (bật/tắt) + sửa lỗi "Tải" timeline
- [ ] D. Dọn code UI Tkinter chết

## Chi tiết từng phần

### A. translator.py
- [ ] Verify `words` (word-timestamps) được giữ nguyên từ whisper_engine.py tới output
- [ ] Đổi prompt AI → yêu cầu trả JSON {sentences: [{text, src_word_start, src_word_end}]}
- [ ] Hàm map index → start/end thật từ words
- [ ] Validate + fallback tỉ lệ ký tự khi mapping lỗi
- [ ] Thêm field timing_source ("word_map" | "ratio_fallback")
- [ ] Auto thêm dấu câu cuối nếu AI quên (_clean_translated_line)
- [ ] Giữ nguyên Google Translate fallback (không tách câu)
- [ ] Test: segment giả 3 câu ghép → verify tách đúng + tổng thời lượng khớp
- [ ] Test: AI trả index sai → verify fallback chạy, không crash
- Commit(s) liên quan: (điền hash khi xong)

### B. audio_dubber.py
- [ ] Thêm allow_speedup=False mặc định vào _fit_dub_segment_sync + render_dubbed_outputs
- [ ] Không đụng _fit_segment_duration (Timeline Editor)
- [ ] Test: audio tràn khung, allow_speedup=False → verify không có atempo, giữ tốc độ gốc
- Commit(s) liên quan:

### C. qt_app.py
- [ ] Checkbox "Dừng lại để kiểm tra bản dịch" (review_before_dub), mặc định bật
- [ ] Tách _start(): step1-3 luôn chạy, sau đó rẽ nhánh theo review_before_dub
- [ ] Bảng review segs_vi, tô màu dòng timing_source="ratio_fallback"
- [ ] Nút "Tiếp tục xử lý" → chạy step4-7 với segs_vi đã xác nhận/sửa tay
- [ ] Đọc src/helpers/preview_helpers.py::resolve_latest_srt_output để hiểu nguyên nhân lỗi Tải
- [ ] Sửa thông báo lỗi "Tải" timeline rõ ràng (phân biệt case enable_dub=False vs sai thư mục)
- [ ] Xóa code chết trùng trong StudioWindow (_dub_timeline_page và các hàm liên quan — liệt kê trong prompt_thuc_thi.md mục C)
- Commit(s) liên quan:

### D. Dọn UI Tkinter chết
- [ ] Kiểm tra components/theme.py và src/types/ có dùng thật không
- [ ] Search toàn repo xác nhận không còn nơi nào import các file sắp xóa
- [ ] Xóa theo nhóm nhỏ + test `python main.py` sau mỗi nhóm (xem danh sách nhóm trong prompt_thuc_thi.md mục D)
- [ ] Rút gọn main.py sau khi xóa launch_gui()
- Commit(s) liên quan:

## Test end-to-end cuối cùng (chỉ làm sau khi A,B,C,D đều DONE)
- [ ] Chạy video thật, enable_dub=True, review_before_dub=True → xác nhận dừng đúng chỗ, bảng review hiện đúng, tiếp tục chạy hết
- [ ] Chạy lại với review_before_dub=False → xác nhận chạy 1 lèo không dừng
- [ ] Chạy video không bật enable_dub → sang tab Chỉnh lồng tiếng bấm Tải → xác nhận thông báo lỗi rõ ràng
- [ ] Xác nhận dub_timeline.json tạo đúng, tab Chỉnh lồng tiếng load được, không còn "im lặng"
- [ ] Xác nhận audio lồng tiếng không tự tua nhanh

## Bước tiếp theo (CẬP NHẬT MỖI LẦN DỪNG — ghi cụ thể, người/phiên sau đọc là làm được ngay)
<!-- Ví dụ: "Đang ở giữa phần A, đã viết xong hàm map index nhưng CHƯA viết fallback. File: src/modules/transcription/translator.py, hàm _map_sentences_to_timing. Việc tiếp theo: viết nhánh fallback khi validate fail, xem lại logic ở dòng ~120." -->

(điền khi dừng)

## Lesson learned (dồn lại theo thời gian, mới nhất lên đầu)
<!-- 📝 ... -->
