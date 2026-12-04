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
- [x] B. audio_dubber.py — tắt auto tăng tốc TTS
- [ ] C. qt_app.py — điểm dừng review (bật/tắt) + sửa lỗi "Tải" timeline
- [ ] D. Dọn code UI Tkinter chết

## Chi tiết từng phần

### A. translator.py
- [x] Verify `words` (word-timestamps) được giữ nguyên từ whisper_engine.py tới output — đã xác nhận bằng segment thật từ checkpoint của chủ repo
- [x] Đổi prompt AI → yêu cầu trả JSON {segments: [{id, sentences: [{text, src_word_start, src_word_end}]}]}
- [x] Hàm map index → start/end thật từ words (`_map_sentences_to_timing`)
- [x] Validate + fallback tỉ lệ ký tự khi mapping lỗi
- [x] Thêm field timing_source ("word_map" | "ratio_fallback")
- [x] Auto thêm dấu câu cuối nếu AI quên (_clean_translated_line)
- [x] Giữ nguyên Google Translate fallback (không tách câu)
- [x] Test: segment giả 3 câu ghép → verify tách đúng + khung đầu/cuối khớp segment gốc
- [x] Test: AI trả index sai → verify fallback chạy, không crash
- [ ] (BỎ QUA theo yêu cầu: chủ repo không có API AI) Chạy với AI THẬT: `venv\Scripts\python.exe scripts\check_ai_translate.py` (mới test mock + server giả)
- Commit(s) liên quan: 80eba94,f1f444f,b10143c,464b605

### B. audio_dubber.py
- [x] Thêm allow_speedup=False mặc định vào _fit_dub_segment_sync + render_dubbed_outputs
- [x] Không đụng _fit_segment_duration (Timeline Editor)
- [x] Test: audio tràn khung, allow_speedup=False → verify không có atempo, giữ tốc độ gốc (unit test + render ffmpeg thật với TTS giả: 2 clip speed 1.0, WAV giữ 3.0s, clip 2 bị đẩy tới 3120ms)
- Commit(s) liên quan: 91d4d54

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

**Phiên code tiếp: Phần C** — `src/qt_app.py`. Chưa viết dòng nào. Thứ tự đề xuất, mỗi việc 1 commit:
1. Đọc `src/helpers/preview_helpers.py::resolve_latest_srt_output`, rồi sửa thông báo lỗi trong `src/views/timeline_editor.py::TimelineEditor.load()`.
2. Xóa code chết trong `StudioWindow` (danh sách ở prompt_thuc_thi.md mục C).
3. Checkbox `review_before_dub` + tách `_start()` + bảng review. Không có AI key thì không dòng nào có `timing_source`.

Chưa kiểm chứng: Phần A chưa chạy với AI thật (chủ repo không có API; không có AI thì app dùng Google, không tách câu). B chưa chạy với VoiceStudio thật.

Việc phát sinh đã xong: panel inspector trong `timeline_editor.py` đè ô lên nhau → bọc `QScrollArea` (`insp_scroll`), thu gọn spinbox; chờ chủ repo xác nhận trên Windows.

Quyết định đã áp dụng ở A (khác chữ trong prompt_thuc_thi.md):
- JSON theo `segments[].id` vì 1 batch có nhiều segment; index từ tính riêng từng segment.
- Câu đầu/cuối khớp biên segment gốc; khoảng lặng giữa câu được giữ nên tổng thời lượng con có thể nhỏ hơn segment gốc.
- AI trả JSON hỏng → Google cả nhóm; AI bỏ sót 1 segment → Google riêng segment đó. Cả hai không có `timing_source`.
- `translation_progress` giờ là list gồm str (Google) hoặc list dict câu (AI).
- Segment con không mang theo `words`.

Cần để ý:
- Segment Whisper tiếng Trung rất ngắn (ví dụ thật: 0.68s, 4 chữ). Một câu hay trải qua nhiều segment, nhưng A chỉ tách trong 1 segment và vẫn ép dấu chấm cuối → có thể ngắt giữa câu khi lồng tiếng.
- `audio_dubber.py::_group_dub_segments` / `_group_dub_segments_with_ai` có thể gộp lại câu đã tách.
- `workflow.py::process_video` đọc lại SRT (`parse_srt`) trước khi lồng tiếng → mất `timing_source` (ảnh hưởng C).

Môi trường test (Linux): `pip install -r requirements.txt pytest`; bỏ qua 5 file import `winsound` (test_all_tabs_ui, test_machine_status, test_qt_app, test_timeline_editor_ui, test_vocal_isolator). 3 test trong test_timeline_media.py fail sẵn trên main ở môi trường này. ffmpeg 6.1 ở đây không hiểu `-/filter_complex` (`_build_dub_track`); muốn render thật phải đổi tạm thành `-filter_complex_script` trong script test, không sửa code.

## Lesson learned (dồn lại theo thời gian, mới nhất lên đầu)
<!-- 📝 ... -->
📝 Test import `src.modules.*` kéo theo cả workflow (cv2, torch...) nên phải cài đủ requirements trước khi chạy test translator.
