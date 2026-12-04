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
- [x] Checkbox "Dừng lại để kiểm tra bản dịch" (review_before_dub), mặc định bật — `qt_app.py::_voice_page`, lưu qua config, chỉ bật được khi tick "Tạo video lồng tiếng Việt" (tắt dub thì không dừng)
- [x] Tách _start(): step1-3 luôn chạy, sau đó rẽ nhánh theo review_before_dub — `workflow.process_video(stop_after_translate=...)` dừng sau step 3 (giữ checkpoint + temp_dir); `StudioWindow._start/_run_worker/_complete/_continue_after_review`; test `tests/test_workflow_checkpoint.py` (10) + `tests/test_review_before_dub.py` (9) pass offscreen
- [ ] Bảng review segs_vi, tô màu dòng timing_source="ratio_fallback"
- [ ] Nút "Tiếp tục xử lý" → chạy step4-7 với segs_vi đã xác nhận/sửa tay — NÚT đã có và chạy tiếp từ step 4 bằng checkpoint (C3); CÒN THIẾU: đưa segs_vi đã sửa tay từ bảng vào qua `workflow.save_reviewed_segments` (C4)
- [x] Đọc src/helpers/preview_helpers.py::resolve_latest_srt_output để hiểu nguyên nhân lỗi Tải — XÁC NHẬN: hàm chỉ tìm thư mục có `file_sub_viet.srt` (tab Xem trước load được), còn `dub_timeline.json` chỉ do `audio_dubber.py` tạo khi enable_dub=True
- [x] Sửa thông báo lỗi "Tải" timeline rõ ràng (phân biệt case enable_dub=False vs sai thư mục) — logic thuần ở `src/utils/timeline_locator.py::locate_dub_timeline`, nối vào `TimelineEditor._load/_on_load_clicked/_report_missing_timeline`; tự động (đổi tab) chỉ cập nhật status+tooltip+log, bấm nút Tải mới hiện hộp thoại; test `tests/test_timeline_locator.py` 6/6 pass; đã chạy thật `load()` + nút Tải trong Qt offscreen (stub torch/whisper)
- [x] Xóa code chết trùng trong StudioWindow — xóa khối 241 dòng (11 hàm trong prompt + `_timeline_output_dir`) và 8 import thừa (`json, QUrl, QAudioOutput, QMediaPlayer, QVideoWidget, QTableWidget, QTableWidgetItem, extract_local_preview_frame`); grep xác nhận không nơi nào ngoài khối dùng; `py_compile` + `pyflakes` sạch; 22 test UI (test_qt_app, test_all_tabs_ui, test_timeline_editor_ui, chạy offscreen với stub winsound/torch/whisper) cho kết quả TRÙNG baseline: 20 pass + 2 lỗi môi trường Linux (`os.startfile`, ffmpeg `-/filter_complex`)
- Commit(s) liên quan: C1 "[C] timeline editor: thông báo rõ khi thiếu dub_timeline.json..."; C2 "[C] qt_app: xóa code chết trùng lặp trong StudioWindow..." (xem SHA bằng `git log --oneline`)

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

**TRẠNG THÁI C4 (cập nhật 2026-12-04):** C4-1 XONG và đã push (`src/utils/review_table.py` + `tests/test_review_table.py`, 11 test pass). C4-2 (bảng `QTableWidget` `review_table` trong `StudioWindow`, tô vàng dòng `ratio_fallback`) và C4-3 (`_continue_after_review` đọc bảng → `rows_to_segments` → `workflow.save_reviewed_segments`, lỗi `ValueError` thì báo ở status và không chạy tiếp) ĐÃ VIẾT nhưng CHƯA CHẠY TEST: nơi viết không có PySide6. Test đã viết sẵn ở `tests/test_review_table_ui.py` và sửa 1 dòng ở `tests/test_review_before_dub.py`.
**VIỆC ĐẦU TIÊN của phiên sau:** chạy `python -m unittest tests.test_review_table tests.test_review_table_ui tests.test_review_before_dub -v` trên máy có Qt (PowerShell: `$env:QT_QPA_PLATFORM="offscreen"`), đọc log, sửa lỗi tận gốc nếu có; test xanh mới tick checkbox "Bảng review" và "Nút Tiếp tục" ở mục C. Sau đó bấm tay trên Windows: dừng đúng sau dịch, bảng hiện, dòng rủi ro tô vàng, sửa 1 ô rồi Tiếp tục → SRT/lồng tiếng dùng bản đã sửa. Các đoạn "Phiên code tiếp" và "C4 làm gì" bên dưới là plan gốc (đã làm, trừ phần chờ test ở trên).
**Phiên code tiếp: Phần C, bước C4** — bảng review trong `src/qt_app.py`. C1, C2, C3 ĐÃ XONG (C3 = `workflow.py` + checkbox/dừng/tiếp tục), đừng làm lại.

Hiện trạng sau C3: bật "Tạo video lồng tiếng Việt" + "Dừng lại để kiểm tra bản dịch" → bấm Xử lý chạy step 1-3 rồi dừng; `StudioWindow._complete` thấy `load_pending_segments(source)` khác None thì hiện status "Đã dịch xong…", chuyển về tab Xử lý (index 0) và hiện `self.continue_button`. Bấm nó → `_continue_after_review` chạy lại `process_video` (checkpoint làm nó nhảy tới step 4) với `stop_after_translate=False`. Hiện chưa có bảng nên chưa sửa được gì trước khi tiếp tục.

**C4 làm gì** (mỗi việc 1 commit):
1. Hàm thuần (không Qt, đặt ví dụ ở `src/utils/review_table.py`): `segments_to_rows(segs_vi)` → list hàng (start, end, text, is_risky) với `is_risky = (timing_source == "ratio_fallback")`; `rows_to_segments(rows, original_segs)` → segs_vi mới, GIỮ nguyên các field khác (như `timing_source`), validate `end > start` và text không rỗng. Unit test không cần Qt.
2. Bảng `QTableWidget` (start, end, text; sửa tay được; tô màu dòng rủi ro; có tooltip giải thích màu). `QTableWidget` hiện không còn import trong `qt_app.py` (C2 đã xóa) → import lại. Chỗ đặt: trong `_complete` nhánh dừng, ngay khi có `segs_vi = load_pending_segments(...)`. Không có AI key thì không dòng nào có `timing_source` → không tô dòng nào.
3. `_continue_after_review`: trước khi chạy tiếp, đọc bảng → `rows_to_segments` → `workflow.save_reviewed_segments(source, segs)`; nếu `ValueError` thì báo lỗi ở status và KHÔNG chạy tiếp.
4. Test offscreen giống `tests/test_review_before_dub.py`.

Ghi chú kỹ thuật: `segs_vi` trong checkpoint đã qua `_apply_subtitle_timing` (offset/scale/speed) nên sửa tay trên bảng là sửa trên thời gian cuối; `timing_source` được giữ vì checkpoint là JSON. Sau step 5 `process_video` vẫn `parse_srt` lại nên `timing_source` mất — không ảnh hưởng vì review diễn ra trước step 4.

Cần người dùng tự xác nhận trên Windows (chưa kiểm chứng được ở Linux): (a) tick dub + review, bấm Xử lý một video thật → dừng đúng sau dịch, status + nút Tiếp tục hiện ở tab Xử lý; (b) bấm Tiếp tục → chạy tới hết; (c) bỏ tick review → chạy một lèo; (d) bỏ tick dub → checkbox review bị mờ; (e) từ C1/C2: status ngắn "Chưa có timeline lồng tiếng" không làm chật header timeline, hộp thoại khi bấm Tải hiện đúng.

Môi trường test đã dùng được ở phiên này (Linux): `apt-get install python3-tk` (vì `src/views/__init__.py` còn import Tkinter chết, chờ Phần D), `pip install PySide6==6.8.3 numpy pillow requests psutil`, chạy `QT_QPA_PLATFORM=offscreen PYTHONPATH=. python -m unittest ...`. Muốn import `src.views.timeline_editor` thì stub `torch, torchaudio, whisper, cv2, yt_dlp` bằng `sys.modules[...] = MagicMock()` (không cần cài torch). `tests.test_timeline_media` lỗi sẵn ở baseline (đã so với trước khi sửa).

Cần người dùng tự xác nhận trên Windows: status ngắn "Chưa có timeline lồng tiếng" không làm chật header timeline; hộp thoại khi bấm Tải hiện đúng.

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
📝 `process_video` đã có checkpoint theo bước (kèm `segs_vi` dạng JSON) → điểm dừng review chỉ cần 1 cờ `stop_after_translate` + 2 hàm đọc/ghi checkpoint, không cần tách pipeline. Test `process_video` phải patch `_log_runtime_memory`/`release_tts_resources` để không phụ thuộc torch/psutil. Test UI: ô giọng (`voice`) rỗng sẽ làm `_start` thoát sớm — phải `setCurrentText` trước.
📝 Khi xóa code chết: grep tên hàm là chưa đủ — phải grep cả các thuộc tính `self.xxx` do khối đó tạo (ở đây 18 thuộc tính) và chạy pyflakes trước/sau để bắt import thành thừa. So kết quả test với baseline (git stash) mới phân biệt được lỗi môi trường với lỗi do mình gây ra.
📝 `load()` của TimelineEditor còn được gọi tự động khi đổi tab (`_switch_page` index 3) → báo lỗi bằng hộp thoại modal ở đó sẽ bật mỗi lần mở tab; tách nút Tải thành slot riêng để chỉ nó hiện hộp thoại. Logic quyết định thông báo nên là hàm thuần (không Qt) để unit test được ở môi trường Linux.
📝 Test import `src.modules.*` kéo theo cả workflow (cv2, torch...) nên phải cài đủ requirements trước khi chạy test translator.
