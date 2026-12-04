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
- [ ] Verify `words` (word-timestamps) được giữ nguyên từ whisper_engine.py tới output — MỚI XÁC NHẬN MỘT PHẦN (model trọng số ngẫu nhiên), CHỜ segment thật
- [ ] Đổi prompt AI → yêu cầu trả JSON {sentences: [{text, src_word_start, src_word_end}]}
- [ ] Hàm map index → start/end thật từ words
- [ ] Validate + fallback tỉ lệ ký tự khi mapping lỗi
- [ ] Thêm field timing_source ("word_map" | "ratio_fallback")
- [ ] Auto thêm dấu câu cuối nếu AI quên (_clean_translated_line) — đã có tham số `ensure_end_punct` + test, CHƯA nối vào đường AI
- [ ] Giữ nguyên Google Translate fallback (không tách câu)
- [ ] Test: segment giả 3 câu ghép → verify tách đúng + tổng thời lượng khớp
- [ ] Test: AI trả index sai → verify fallback chạy, không crash
- Commit(s) liên quan: 80eba94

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

**ĐANG CHỜ (chặn phần mapping):** cần 1 segment THẬT có `words`. Chạy ở gốc repo trên Windows (PowerShell), đọc checkpoint của lần xử lý gần nhất:

```
venv\Scripts\python.exe -c "import json,glob,os; p=max(glob.glob('output/*/pipeline_checkpoint.json'),key=os.path.getmtime); s=json.load(open(p,encoding='utf-8'))['segs'][0]; print(p); print(json.dumps(s))"
```

Đã biết:
- `src/modules/transcription/whisper_engine.py::_run_transcription` + `_tighten_segment_timing` giữ `words` (key: word/start/end/probability).
- Nhánh `except TypeError` trong `_run_transcription` bỏ `word_timestamps` → segment không có `words` → phải fallback.
- `translator.py::translate()` dựng dict mới nên làm rơi `words`.
- `segment.start/end` đã bị cắt sát (-0.04/+0.08s) → cần clamp word time vào khung segment.

Sau khi xác nhận, làm theo thứ tự:
1. `translator.py::_map_sentences_to_timing(segment, sentences)` (hàm mới): validate index (int, trong khoảng, tăng dần, không chồng) → `word_map`; sai/thiếu `words` → `ratio_fallback`. Unit test trong `tests/test_translator.py`.
2. Prompt JSON + parse trong đường AI (`_build_ai_system_prompt`, `_translate_with_ai`, `_translate_batch`), gọi `_clean_translated_line(..., ensure_end_punct=True)`. Google giữ nguyên.
3. `translate()` + `workflow.py::process_video` (`translation_progress`): hiện là list[str] 1 phần tử/segment, resume phải giữ được cả danh sách câu con.

Đề xuất cần chủ repo duyệt (khác chữ trong prompt_thuc_thi.md):
- 1 batch có nhiều segment → JSON `{"segments":[{"id":0,"sentences":[...]}]}`, index từ tính riêng theo từng segment.
- Câu đầu bắt đầu = segment.start, câu cuối kết thúc = segment.end, mốc giữa lấy từ words → khớp khung gốc, nhưng tổng thời lượng các con nhỏ hơn segment gốc nếu có khoảng lặng giữa câu.

Rủi ro ngoài Phần A (xử lý trước test end-to-end, nếu không câu sẽ bị gộp ngược):
- `audio_dubber.py::_group_dub_segments` gộp lại 2 câu nếu khoảng nghỉ < 0.18s; `_group_dub_segments_with_ai` cũng gom cụm.
- `workflow.py::process_video` đọc lại SRT (`parse_srt`) trước khi lồng tiếng → mất `timing_source` (ảnh hưởng Phần C).

Môi trường test: `pip install -r requirements.txt pytest`; baseline `tests/test_translator.py` + `tests/test_whisper_engine.py` = 17 pass, sau commit trên = 18 pass.

## Lesson learned (dồn lại theo thời gian, mới nhất lên đầu)
<!-- 📝 ... -->
📝 Test import `src.modules.*` kéo theo cả workflow (cv2, torch...) nên phải cài đủ requirements trước khi chạy test translator.
