# Tiến độ thực thi prompt_thuc_thi.md

> NHÁNH GIT:
> - Phần A, B, C → làm trên nhánh `feature/ai-translate-timeline-rework`
> - Phần D (dọn UI chết) → nhánh riêng `chore/cleanup-dead-ui`, KHÔNG gộp chung với A/B/C
> - Account/phiên mới: LUÔN `git checkout <đúng nhánh>` + `git pull` TRƯỚC khi đọc tiếp file này
> - KHÔNG merge `feature/ai-translate-timeline-rework` vào `main` cho tới khi A, B, C đều DONE và pass hết mục "Test end-to-end cuối cùng" bên dưới
> - 2026-12-05: nhánh feature đã vào `main` (PR #4, trước khi chạy end-to-end). Sau đó nhánh feature được fast-forward lên `main` (c179e49) rồi làm phần I trên nhánh feature; phần I CHƯA vào `main`.

> Quy tắc dùng file này:
> - Cuối MỖI phiên code (nhất là khi sắp hết token), BẮT BUỘC cập nhật file này trước khi dừng.
> - Phiên mới (account khác): đọc file này + prompt_thuc_thi.md trước, rồi tiếp tục đúng "Bước tiếp theo" — KHÔNG code lại từ đầu, KHÔNG bỏ qua phần đã đánh dấu DONE.
> - Mỗi bước nhỏ xong + test pass → commit git ngay (message nêu rõ phần nào), không gộp nhiều việc vào 1 commit lớn.

## Trạng thái tổng quan
- [ ] A. translator.py — tách câu + timing thật + dấu câu cuối
- [x] B. audio_dubber.py — tắt auto tăng tốc TTS
- [x] C. qt_app.py — điểm dừng review (bật/tắt) + sửa lỗi "Tải" timeline
- [x] D. Dọn code UI Tkinter chết — D1–D4 đã vào `main` (merge df0b733, 2026-12-05); còn D7 (Tkinter sót trong `machine_status.py`, `preview_helpers.py`, tài liệu) chưa làm
- [ ] E. Xuất/nhập bản dịch + sửa UI + không gộp câu (chỉ còn E1 chờ Windows)
- [ ] F. Lỗi tab Chỉnh lồng tiếng hiện video cũ: F1 DONE; F2 hoãn (không tái hiện được)
- [x] H. Dịch thủ công bằng Gemini khi Google 429 (H1a, H1b, H2 DONE, đã test tay trên Windows)
- [ ] I. Prompt dịch AI: xưng hô đúng ngữ cảnh + văn phong tiếng Việt (code + test Linux xong; còn chủ repo chạy với Gemini thật)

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
- [x] Bảng review segs_vi, tô màu dòng timing_source="ratio_fallback" — `qt_app.py::_show_review_table` (QTableWidget 3 cột Bắt đầu/Kết thúc/Bản dịch, nền #fff3c4 + tooltip cho dòng ratio_fallback, ẩn khi xử lý xong/lỗi/bắt đầu lại); test `tests/test_review_table_ui.py` pass
- [x] Nút "Tiếp tục xử lý" → chạy step4-7 với segs_vi đã xác nhận/sửa tay — `_continue_after_review` đọc bảng → `rows_to_segments` → `workflow.save_reviewed_segments` rồi chạy tiếp từ step 4; `ValueError` (dòng rỗng, end<=start, thời gian sai) → báo "Dòng N" ở status, KHÔNG chạy tiếp; test pass
- [x] Đọc src/helpers/preview_helpers.py::resolve_latest_srt_output để hiểu nguyên nhân lỗi Tải — XÁC NHẬN: hàm chỉ tìm thư mục có `file_sub_viet.srt` (tab Xem trước load được), còn `dub_timeline.json` chỉ do `audio_dubber.py` tạo khi enable_dub=True
- [x] Sửa thông báo lỗi "Tải" timeline rõ ràng (phân biệt case enable_dub=False vs sai thư mục) — logic thuần ở `src/utils/timeline_locator.py::locate_dub_timeline`, nối vào `TimelineEditor._load/_on_load_clicked/_report_missing_timeline`; tự động (đổi tab) chỉ cập nhật status+tooltip+log, bấm nút Tải mới hiện hộp thoại; test `tests/test_timeline_locator.py` 6/6 pass; đã chạy thật `load()` + nút Tải trong Qt offscreen (stub torch/whisper)
- [x] Xóa code chết trùng trong StudioWindow — xóa khối 241 dòng (11 hàm trong prompt + `_timeline_output_dir`) và 8 import thừa (`json, QUrl, QAudioOutput, QMediaPlayer, QVideoWidget, QTableWidget, QTableWidgetItem, extract_local_preview_frame`); grep xác nhận không nơi nào ngoài khối dùng; `py_compile` + `pyflakes` sạch; 22 test UI (test_qt_app, test_all_tabs_ui, test_timeline_editor_ui, chạy offscreen với stub winsound/torch/whisper) cho kết quả TRÙNG baseline: 20 pass + 2 lỗi môi trường Linux (`os.startfile`, ffmpeg `-/filter_complex`)
- Commit(s) liên quan: C1 "[C] timeline editor: thông báo rõ khi thiếu dub_timeline.json..."; C2 "[C] qt_app: xóa code chết trùng lặp trong StudioWindow..." (xem SHA bằng `git log --oneline`); C3 c255ba3 + e2db1bb; C4 ff71032 (review_table.py), 97e3139 (bảng review), 23e90c9 (Tiếp tục lưu bản đã sửa)

### D. Dọn UI Tkinter chết — làm ở nhánh `chore/cleanup-dead-ui`, ĐÃ GỘP vào nhánh feature
- Trạng thái (ghi 2026-12-05 từ git, CHƯA chạy test nhánh này): nhánh `origin/chore/cleanup-dead-ui` đã có 4 commit: D1 4f75edd (xóa `src/controllers/`, `helpers/{event_handlers,pipeline_helpers,state_helpers}.py`, `src/types/`), D2 7e002e6 (xóa 4 view Tkinter, `views/__init__.py` chỉ còn docstring), D3 b9a5b85 (xóa components Tkinter + `demo_ui_components.py`), D4 8d045b3 (`main.py` bỏ `launch_gui()` + `_apply_ttk_theme()`).
- [x] `components/theme.py` ĐƯỢC dùng thật (`machine_status.py` import `.theme`) → giữ. `src/types/` không còn nơi nào tham chiếu → đã xóa ở D1.
- [x] Xóa theo nhóm D1–D4, mỗi nhóm 1 commit; `main.py` đã rút gọn chỉ còn `launch_qt()`.
- [x] D5. Kiểm chứng trên cây đã gộp (2026-12-05, Linux): 196 test, đúng 5 lỗi môi trường cũ; grep không còn code nào import module đã xóa (chỉ còn nhắc trong tài liệu `CLAUDE.md`, `AGENTS.md`, `.planning/`). CHƯA mở app thật (`python main.py`) trên Windows.
- [x] D6. Đã gộp vào `main`: PR #4 (feature, merge 39eccb2) rồi `chore/cleanup-dead-ui` (merge df0b733). Kiểm tra trên GitHub (2026-12-05, Linux): 0 file chết còn trên `main`, `main.py` hết `launch_gui`, 196 test = đúng 5 lỗi môi trường cũ.
- [ ] D7. Còn sót Tkinter (phát hiện khi gộp, chưa xử lý): `src/components/machine_status.py` còn `class MachineStatusPanel(tk.Frame)` và `import tkinter`, `src/helpers/preview_helpers.py` còn `import tkinter as tk`; `qt_app.py` chỉ dùng `collect_machine_status`. Tài liệu `CLAUDE.md` (dòng 26) và `AGENTS.md` (dòng 65) còn nhắc `log_view.py`/`controllers/` đã xóa. Cần plan riêng trước khi sửa.
- Commit(s) liên quan: 4f75edd, 7e002e6, b9a5b85, 8d045b3 (trên nhánh chore)

### E. Xuất/nhập bản dịch + sửa UI + không gộp câu
- [ ] E1. Sửa UI các card đè nhau ở tab Xử lý (`qt_app.py::_studio_page` bọc `QScrollArea`) — code xong; `tests/test_studio_scroll_ui.py` PASS trên Linux offscreen (2026-12-04); CHƯA chạy trên Windows, tick sau khi pass trên Windows
- [x] E2. `ensure_sentence_end`: mỗi câu có dấu kết câu (khi nhập file và khi bấm "Tiếp tục xử lý") — `utils/text_utils.py::ensure_sentence_end`, áp dụng trong `review_table.rows_to_segments` (phần khi nhập file nằm ở E3); `tests/test_sentence_end.py` + test_review_table pass. Rủi ro còn lại: segment Whisper tiếng Trung rất ngắn có thể bị ép dấu chấm giữa câu (CHƯA giải quyết)
- [x] E3. `src/utils/translation_io.py`: xuất/nhập bản dịch + unit test — `export_for_translation` / `import_translation` (mỗi id đúng 1 lần, chặn thiếu/trùng/chồng thời gian do file sửa, giữ original + timing_source); `tests/test_translation_io.py` pass. Chưa hỗ trợ tách 1 câu thành nhiều
- [x] E4. Nút "Xuất file để dịch" / "Nhập bản đã sửa" trong card "Kiểm tra bản dịch" — `qt_app.py::_export_translation` (xuất đúng nội dung đang trên bảng) / `_import_translation` (lỗi thì giữ nguyên bảng, không tự chạy tiếp); `tests/test_translation_io_ui.py` 5 pass (Linux offscreen, hộp thoại file được patch)
- [x] E5. Cập nhật PROGRESS.md
- [x] E6. Không gộp câu khi lồng tiếng — `render_dubbed_outputs(merge_clusters=False)` mặc định, `_segments_as_clusters`; `True` giữ cách gộp cũ (AI/timing); test trong `tests/test_audio_dubber.py` (TTS/ffmpeg giả, CHƯA chạy VoiceStudio thật)
- Commit(s) liên quan: E0 95336e3; E1 a4dc685; E2 dbbd17a; E3 dd77c4e; E4 76aba46; E6 2084b67

### F. Lỗi tab Chỉnh lồng tiếng hiện video cũ (2026-12-05) — F1 DONE (đã test Windows); F2 hoãn (không tái hiện được)
Triệu chứng (chủ repo báo): nhập link 1, xử lý bình thường, tab Chỉnh lồng tiếng bình thường. Dán link 2, xử lý bình thường, nhưng HÌNH là video 1 còn phụ đề + tiếng đúng video 2. Chủ repo xác nhận thêm: ngay trong thư mục output của link 2, video lồng tiếng và sub đúng link 2 nhưng hình là link 1 → lỗi sinh ra lúc xử lý, KHÔNG phải ở tab Chỉnh lồng tiếng.
- [x] F0. Chủ repo xác nhận thư mục output của link 2 mang hình video 1 → giả thuyết `ytdlp_wrapper.py::download` dùng lại `output/_temp/raw_video.mp4` cũ (yt-dlp bỏ qua tải khi file đích đã có) ĐÚNG HƯỚNG. Ghi chú: bản PROGRESS trước ghi nhầm là đã loại giả thuyết này.
- [x] F1. Code ĐÃ COMMIT e7ececa (`ytdlp_wrapper.py::clean_stale_downloads` gọi ở dòng ~440 trong `download()`, `workflow.py` finally log cảnh báo, `tests/test_stale_download_cleanup.py`). Đã kiểm chứng (2026-12-05, Linux, nhánh feature): 4 test PASS; mutation check (bỏ dòng gọi `clean_stale_downloads`) → test `test_second_download_returns_new_video_not_the_stale_one` FAIL ("VIDEO CU" vs "VIDEO MOI") nên test có giá trị. Chủ repo đã chạy thật trên Windows (2026-12-05): test OK → F1 DONE.
- [ ] F2. HOÃN (2026-12-05): chủ repo xử lý 2 link liên tiếp, mở tab Chỉnh lồng tiếng thấy ĐÚNG video link 2 → chưa tái hiện được lỗi ngoài đời. Phân tích code vẫn cho thấy rủi ro: `qt_app.py::_switch_page` (~298-301) chỉ gọi `timeline_editor.load()` khi `project is None`, nên nếu từng mở tab này trong cùng phiên chạy app rồi mới xử lý video mới thì có thể giữ timeline cũ (chưa xác nhận bằng test; có thể chủ repo đã khởi động lại app giữa 2 link). Plan đã trình bày (F2a hàm thuần `decide_timeline_reload` trong `timeline_locator.py`, F2b `timeline_editor.py`, F2c `_switch_page`), CHƯA code. Làm lại nếu gặp triệu chứng.
- [ ] F3. Test (unit + chạy thật 2 video liên tiếp trên Windows), commit riêng từng phần, message ghi "[F1]" / "[F2]".
- Commit(s) liên quan: F1 e7ececa; F2 chưa có

### H. Dịch thủ công bằng AI ngoài (Gemini) khi Google 429 — GHI BÙ 2026-12-05 (commit đã có trong git nhưng trước đó chưa được ghi ở đây)
- [x] H1a. `src/utils/translation_io.py::export_for_manual_translation` / `import_manual_translation` (đủ id, text không rỗng, không còn chữ Hán, khóa thời gian theo bản nhận dạng, thêm dấu kết câu); `tests/test_manual_translation.py` — fc2c558
- [x] H1b. `src/modules/manual_translation.py::export_source_for_translation` / `import_translation_to_checkpoint` (nhập bản Gemini vào checkpoint bước 2 → ghi `segs_vi`, `current_step=3`, lần Xử lý sau chạy từ bước 4, lỗi thì giữ checkpoint) ; `tests/test_manual_translation_workflow.py` — 234fd18
- 21 test của F1+H1 PASS trên Linux (2026-12-05).
- [x] H2. Nối vào UI (commit "[H2]"): card "Dịch thủ công bằng AI ngoài (Gemini)" ở tab Xử lý, `qt_app.py::_manual_export` / `_manual_import`, hiện trong `_failed` khi `has_pending_source`, ẩn khi `_start`; test `tests/test_manual_translation_ui.py` 7 pass (Linux offscreen, mutation check bỏ `manual_panel.show()` → 2 test fail). Toàn bộ test: 196, vẫn đúng 5 lỗi môi trường cũ. Chủ repo đã bấm tay trên Windows (2026-12-05): chạy ổn.

### I. Prompt dịch AI — xưng hô + văn phong tiếng Việt (2026-12-05)
- [x] I1. `src/utils/translation_style.py::VIETNAMESE_STYLE_RULES` (luật dùng chung); `translation_io.py::_GUIDE` + `guide_text()` (`huong_dan_cho_AI.txt`): mục BỐI CẢNH VIDEO, chốt bảng xưng hô trước khi sửa, rà soát lại — 06d2377
- [x] I2. `translation_io.py::_MANUAL_PROMPT` / `manual_prompt_text` (`prompt_gemini_dich.txt`) dùng cùng bộ luật — 0919017
- [x] I3. `translator.py::_build_ai_system_prompt`: chèn bộ luật khi ngôn ngữ đích bắt đầu bằng "vi"; giữ xưng hô theo phần ngữ cảnh câu trước; định dạng JSON vẫn ở cuối — 054c6ab
- [x] I1b. `DUBBING_FIT_RULES`: giới hạn ~4 tiếng/giây chỉ là mức tham khảo, không được làm câu cụt; nói rõ cách trả tiếp khi bị cắt — 83b4693
- [x] Test (Linux offscreen, 2026-12-05): `tests/test_translation_prompts.py` 6 pass; toàn bộ 202 test, tập lỗi trùng mốc trước khi sửa (5 lỗi môi trường); pyflakes sạch trên các file sửa
- [x] Chạy thử prompt `huong_dan_cho_AI.txt` bằng một AI độc lập (KHÔNG phải Gemini) trên 6 câu mẫu tự soạn (chạy trước I1b): `import_translation` nhận đủ 6 dòng; xưng hô mẹ/con, "cả nhà ơi", Vương Vĩ, "mười tệ" đúng
- [ ] Chủ repo chạy với Gemini thật trên file 109 dòng: điền mục BỐI CẢNH VIDEO → dán prompt + JSON → "Nhập bản đã sửa" nhận file → nghe thử lồng tiếng

## Test end-to-end cuối cùng (chỉ làm sau khi A,B,C,D đều DONE)
- [ ] Chạy video thật, enable_dub=True, review_before_dub=True → xác nhận dừng đúng chỗ, bảng review hiện đúng, tiếp tục chạy hết
- [ ] Chạy lại với review_before_dub=False → xác nhận chạy 1 lèo không dừng
- [ ] Chạy video không bật enable_dub → sang tab Chỉnh lồng tiếng bấm Tải → xác nhận thông báo lỗi rõ ràng
- [ ] Xác nhận dub_timeline.json tạo đúng, tab Chỉnh lồng tiếng load được, không còn "im lặng"
- [ ] Xác nhận audio lồng tiếng không tự tua nhanh

## Bước tiếp theo (CẬP NHẬT MỖI LẦN DỪNG — ghi cụ thể, người/phiên sau đọc là làm được ngay)

**CẬP NHẬT 2026-12-05 (phiên làm phần I, nhánh `feature/ai-translate-timeline-rework`). Chỉ mục này là việc hiện hành; phần "Ghi chép cũ" bên dưới là lịch sử.**
1. Phần I: code xong, KHÔNG còn code dở. Chủ repo: `git checkout feature/ai-translate-timeline-rework` + `git pull`, chạy `venv\Scripts\python.exe -m unittest tests.test_translation_prompts tests.test_translation_io tests.test_manual_translation`, rồi mở app bấm "Xuất file để dịch" lại để sinh `huong_dan_cho_AI.txt` mới và thử Gemini thật (dòng cuối của mục I). Ổn thì tick I và tạo PR vào `main`.
2. Chủ repo chạy bù 5 mục "Test end-to-end cuối cùng" trên Windows (feature + chore đã vào `main` khi chưa test).
3. D7 (việc code kế tiếp, cần trình plan trước, làm ở nhánh mới tách từ `main`, KHÔNG trên nhánh feature): `src/components/machine_status.py` dòng 4 `import tkinter`, dòng 31 `class MachineStatusPanel(tk.Frame)` (`qt_app.py` chỉ dùng `collect_machine_status`); `src/helpers/preview_helpers.py` dòng 4 `import tkinter as tk` (còn được `qt_app.py` và `views/timeline_editor.py` import, phải xem hàm nào dùng `tk`); tài liệu `CLAUDE.md` dòng 26, `AGENTS.md` dòng 65.
4. F2: HOÃN, chỉ làm nếu tái hiện được lỗi (plan F2a–F2c ở mục F).
5. Ý tưởng chưa được yêu cầu, chưa làm: đường API chỉ gửi 4 câu ngữ cảnh trước giữa các batch (`translator.py::_translate_batch`), tăng lên có thể giữ xưng hô ổn hơn; `import_translation` chưa chặn chữ Hán còn sót như `import_manual_translation`.

Test trên Linux: `PYTHONPATH=<thư mục chứa sitecustomize.py stub các module thiếu: torch, torchaudio, whisper, cv2, yt_dlp, winsound, tkinter>:. QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -t .` (cần `pip install PySide6==6.8.3 numpy pillow requests psutil`). Mốc: 202 test, 5 lỗi môi trường (`test_all_tabs_ui::test_tab3...`, `test_timeline_media` x3 do ffmpeg 6.1 `-/filter_complex`, `test_qt_app::test_open_output...`).

### Ghi chép cũ (lịch sử, KHÔNG phải việc tiếp theo)

**CẬP NHẬT 2026-12-05 (phiên Linux, nhánh `feature/ai-translate-timeline-rework`):**
1. F1: DONE (chủ repo test OK trên Windows 2026-12-05).
2. F2 (HOÃN, chỉ làm nếu tái hiện được lỗi): `src/qt_app.py::_switch_page` (dòng ~298-301) chỉ gọi `timeline_editor.load()` khi `project is None`. Hướng: `TimelineEditor` nhớ thư mục output đã tải (`_loaded_dir`), `_switch_page` tải lại khi `config['last_render_dir']` đổi; nếu `_dirty` thì lưu bản cũ trước khi nạp mới (`views/timeline_editor.py` ~918-919, `_load` ~937). Logic quyết định (tải lại hay không) tách thành hàm thuần ở `src/utils/timeline_locator.py` để unit test không cần Qt. Commit "[F2]" riêng.
3. H2 XONG và đã được chủ repo kiểm tra tay trên Windows (ổn). Quy trình đã dùng: gây/chờ lỗi Google 429 → card hiện → "Xuất file cho Gemini" (file nằm trong thư mục output của video) → dán vào Gemini → "Nhập bản Gemini đã dịch" → bấm Xử lý, phải chạy từ bước 4 mà không gọi Google.
4. Baseline test Linux hiện tại: 196 test, 5 lỗi môi trường có sẵn (`test_all_tabs_ui::tab3...`, `test_timeline_media` x3 do ffmpeg 6.1 không hiểu `-/filter_complex`, `test_qt_app::test_open_output...` do `os.startfile`/đường dẫn Windows). Chạy test: `PYTHONPATH=<thư mục chứa sitecustomize.py stub torch/whisper/cv2/yt_dlp/winsound/tkinter>:. QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -t .` (cần `pip install PySide6==6.8.3 numpy pillow requests psutil`).

**ƯU TIÊN (2026-12-05): feature và chore đều đã vào `main`, NHƯNG mục "Test end-to-end cuối cùng" CHƯA tick — gộp trước khi test, vi phạm quy tắc ở đầu file, cần chạy bù. Việc tiếp: (1) chủ repo chạy `python main.py` + 5 mục end-to-end trên Windows; (2) D7 dọn Tkinter sót (cần plan trước). F2 chỉ làm nếu tái hiện được lỗi.**

**Phiên code tiếp: không còn việc code nào của E. Việc đầu tiên là chủ repo kiểm tra trên Windows (dưới đây); sau đó mới làm Phần D trên nhánh riêng `chore/cleanup-dead-ui`.**

Trạng thái E (2026-12-04): E2, E3, E4, E6 DONE; E1 chờ Windows. Toàn bộ test trên Linux offscreen: 163 pass, 5 fail. 5 test fail này đã fail y hệt trước khi sửa E4/E6 (mốc 156 pass): `test_all_tabs_ui` (1), `test_qt_app::test_open_output...` (`os.startfile`), `test_timeline_media` (3); log mốc có lỗi ffmpeg 6.1 không hiểu `-/filter_complex`.

Cần chủ repo làm trên Windows:
1. `$env:QT_QPA_PLATFORM="offscreen"; venv\Scripts\python.exe -m unittest tests.test_studio_scroll_ui tests.test_translation_io_ui tests.test_audio_dubber` → pass thì tick E1 và mục E ở "Trạng thái tổng quan".
2. Bấm tay: dịch xong → "Xuất file để dịch" → sửa file JSON → "Nhập bản đã sửa" → bảng đổi đúng → "Tiếp tục xử lý".
3. Lồng tiếng thật bằng VoiceStudio: mỗi câu là một clip trên Timeline; nghe xem có bị rời rạc ở các đoạn Whisper quá ngắn không (E2 ép dấu chấm + E6 không gộp).

Hạn chế đã biết của E4: nếu tự sửa thời gian trên bảng cho chồng nhau rồi xuất, lúc nhập lại file đó vẫn so với thời gian trước khi sửa tay nên bị báo chồng thời gian.

Phần D: tạo `chore/cleanup-dead-ui` từ `main`, grep xem `src/components/theme.py` và `src/types/` có dùng thật không, xóa theo nhóm nhỏ, mỗi nhóm 1 commit.

Trạng thái C4 (2026-12-04): XONG, test pass trên Windows (venv, offscreen): `tests.test_review_table` 11 + `tests.test_review_table_ui` 8 + `tests.test_review_before_dub` 9 = 28 OK. Commit: ff71032 (C4-1 `src/utils/review_table.py`), 97e3139 (C4-2 bảng review + tô vàng `ratio_fallback`), 23e90c9 (C4-3 `_continue_after_review` → `rows_to_segments` → `workflow.save_reviewed_segments`). Test Qt cần `$env:QT_QPA_PLATFORM="offscreen"` và `venv\Scripts\python.exe`.

Việc tiếp theo, theo thứ tự:
1. Chủ repo tự bấm thử trên Windows với video thật (mục "Cần người dùng tự xác nhận" bên dưới + "Test end-to-end cuối cùng"). Riêng C4: bảng review hiện đúng sau khi dịch; dòng `ratio_fallback` tô vàng; sửa 1 ô rồi bấm Tiếp tục → SRT/lồng tiếng dùng bản đã sửa; xóa trống 1 ô bản dịch → báo "Dòng N" và không chạy tiếp.
2. Phần D: `git checkout main`, `git pull`, `git checkout -b chore/cleanup-dead-ui`. Việc đầu: grep toàn repo xem `src/components/theme.py` và `src/types/` có được dùng thật không, rồi xóa theo nhóm nhỏ như prompt_thuc_thi.md mục D, chạy thử `python main.py` sau mỗi nhóm, mỗi nhóm 1 commit.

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
- (Đã xử lý ở E6) `_group_dub_segments*` chỉ chạy khi `merge_clusters=True`.
- `workflow.py::process_video` đọc lại SRT (`parse_srt`) trước khi lồng tiếng → mất `timing_source` (ảnh hưởng C).

Môi trường test (Linux): `pip install -r requirements.txt pytest`; bỏ qua 5 file import `winsound` (test_all_tabs_ui, test_machine_status, test_qt_app, test_timeline_editor_ui, test_vocal_isolator). 3 test trong test_timeline_media.py fail sẵn trên main ở môi trường này. ffmpeg 6.1 ở đây không hiểu `-/filter_complex` (`_build_dub_track`); muốn render thật phải đổi tạm thành `-filter_complex_script` trong script test, không sửa code.

## Lesson learned (dồn lại theo thời gian, mới nhất lên đầu)
<!-- 📝 ... -->
📝 Luật dùng cho nhiều prompt phải nằm ở một hằng số chung (`translation_style.py`), không chép tay vào từng prompt. Prompt cũng phải được chạy thử: lần chạy bằng AI độc lập cho thấy giới hạn độ dài cứng làm AI cắt cả giới từ. Đầu phiên phải so PROGRESS.md của nhánh feature với `main`: ở đây `main` mới hơn, đọc riêng nhánh feature sẽ làm nhầm F2 đã hoãn.
📝 Mục "Bước tiếp theo" phải được cập nhật ngay khi thêm phần mới (E đã thêm nhưng mục này vẫn trỏ sang D). Test hành vi gộp câu cần dữ liệu đủ sát nhau để cách gộp cũ thật sự gộp, nếu không test không chứng minh được gì. Test Qt chạy được trên Linux offscreen bằng cách stub `winsound/torch/whisper/cv2/yt_dlp/tkinter` qua `sitecustomize.py` đặt ngoài repo.
📝 Bảng review: hàm thuần `review_table.py` giữ nguyên giá trị gốc khi ô không bị sửa (ngưỡng > nửa ms, vì ô hiển thị `mm:ss.mmm`), nên mở bảng rồi bấm Tiếp tục không làm lệch timing. Khi `_continue_after_review` bắt đầu gọi `workflow.save_reviewed_segments`, test cũ phải patch `src.qt_app.save_reviewed_segments`. Chạy test Qt phải dùng Python của `venv` (Python hệ thống không có PySide6).
📝 `process_video` đã có checkpoint theo bước (kèm `segs_vi` dạng JSON) → điểm dừng review chỉ cần 1 cờ `stop_after_translate` + 2 hàm đọc/ghi checkpoint, không cần tách pipeline. Test `process_video` phải patch `_log_runtime_memory`/`release_tts_resources` để không phụ thuộc torch/psutil. Test UI: ô giọng (`voice`) rỗng sẽ làm `_start` thoát sớm — phải `setCurrentText` trước.
📝 Khi xóa code chết: grep tên hàm là chưa đủ — phải grep cả các thuộc tính `self.xxx` do khối đó tạo (ở đây 18 thuộc tính) và chạy pyflakes trước/sau để bắt import thành thừa. So kết quả test với baseline (git stash) mới phân biệt được lỗi môi trường với lỗi do mình gây ra.
📝 `load()` của TimelineEditor còn được gọi tự động khi đổi tab (`_switch_page` index 3) → báo lỗi bằng hộp thoại modal ở đó sẽ bật mỗi lần mở tab; tách nút Tải thành slot riêng để chỉ nó hiện hộp thoại. Logic quyết định thông báo nên là hàm thuần (không Qt) để unit test được ở môi trường Linux.
📝 Test import `src.modules.*` kéo theo cả workflow (cv2, torch...) nên phải cài đủ requirements trước khi chạy test translator.
