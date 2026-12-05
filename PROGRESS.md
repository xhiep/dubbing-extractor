# Tiến độ thực thi prompt_thuc_thi.md

> NHÁNH GIT:
> - Phần A, B, C → làm trên nhánh `feature/ai-translate-timeline-rework`
> - Phần D (dọn UI chết) → nhánh riêng `chore/cleanup-dead-ui`, KHÔNG gộp chung với A/B/C
> - Account/phiên mới: LUÔN `git checkout <đúng nhánh>` + `git pull` TRƯỚC khi đọc tiếp file này
> - KHÔNG merge `feature/ai-translate-timeline-rework` vào `main` cho tới khi A, B, C đều DONE và pass hết mục "Test end-to-end cuối cùng" bên dưới
> - 2026-12-05: nhánh feature đã vào `main` (PR #4, trước khi chạy end-to-end). Sau đó nhánh feature được fast-forward lên `main` (c179e49) rồi làm phần I trên nhánh feature; phần I CHƯA vào `main`.
> - 2026-12-05 (phiên lập plan J/K): chỉ sửa PROGRESS.md, CHƯA đụng dòng code nào. Phần J và K làm trên nhánh `feature/ai-translate-timeline-rework` theo yêu cầu của chủ repo. Nội dung chi tiết của J/K nằm trong file này (không có trong prompt_thuc_thi.md).

> - 2026-12-05 (phiên thêm K-g/K8): chủ repo báo dòng sub Việt xuống dòng khi chữ còn ngắn. Chỉ sửa PROGRESS.md (K-g + K8), CHƯA đụng code, CHƯA tái hiện/đo bằng video thật.

> Quy tắc dùng file này:
> - Cuối MỖI phiên code (nhất là khi sắp hết token), BẮT BUỘC cập nhật file này trước khi dừng.
> - Phiên mới (account khác): đọc file này + prompt_thuc_thi.md trước, rồi tiếp tục đúng "Bước tiếp theo" — KHÔNG code lại từ đầu, KHÔNG bỏ qua phần đã đánh dấu DONE.
> - Mỗi bước nhỏ xong + test pass → commit git ngay (message nêu rõ phần nào), không gộp nhiều việc vào 1 commit lớn.

## Trạng thái tổng quan
- [x] L. Gộp tab 'Xem trước' vào 'Biên tập video' + tự lưu thiết lập (chủ repo test OK trên Windows 2026-12-05)
- [ ] A. translator.py — tách câu + timing thật + dấu câu cuối
- [x] B. audio_dubber.py — tắt auto tăng tốc TTS
- [x] C. qt_app.py — điểm dừng review (bật/tắt) + sửa lỗi "Tải" timeline
- [x] D. Dọn code UI Tkinter chết — D1–D4 đã vào `main` (merge df0b733, 2026-12-05); còn D7 (Tkinter sót trong `machine_status.py`, `preview_helpers.py`, tài liệu) chưa làm
- [ ] E. Xuất/nhập bản dịch + sửa UI + không gộp câu (chỉ còn E1 chờ Windows)
- [ ] F. Lỗi tab Chỉnh lồng tiếng hiện video cũ: F1 DONE; F2 hoãn (không tái hiện được)
- [x] H. Dịch thủ công bằng Gemini khi Google 429 (H1a, H1b, H2 DONE, đã test tay trên Windows)
- [ ] I. Prompt dịch AI: xưng hô đúng ngữ cảnh + văn phong tiếng Việt (code + test Linux xong; còn chủ repo chạy với Gemini thật)
- [ ] J. Che sub gốc — ĐỔI HƯỚNG 2026-12-05: dải chỉnh tay ngang full, suốt video; code xong, test Windows 41/41 OK, chờ bấm tay video thật. Xem 'Bước tiếp theo'
- [ ] K. Tab Chỉnh lồng tiếng: chỉnh lên/xuống sub Việt, khớp video xuất — K1, K2, K3, K6, K-e DONE (Linux, chờ Windows); K5 làm một phần; còn K4, phần còn lại của K5, K7 (tùy chọn)

- [ ] K1+K3 (một phần của K; K1 test đã pass Windows 32/32, K3 DONE Linux chờ Windows). DONE ở Linux 2026-12-05 (K1a `169a76d`, K1b `ae4acdc` trong patch; chờ Windows): overlay tab Chỉnh lồng tiếng tính lề/cỡ chữ theo kích thước video GỐC. K2–K7 chưa làm
- [ ] K-g/K8. Sub Việt xuống dòng khi chữ còn ngắn chưa hợp lý (chủ repo báo 2026-12-05) — g5 ĐÃ TÁI HIỆN BẰNG SỐ ĐO + ĐÃ SỬA ở Linux (K8f-1..3, 2026-12-05); CHỜ chủ repo xác nhận trên Windows. K8a–K8e hạ ưu tiên (video xuất không lỗi); xem mục K (K-g, K8f)
- [x] M. Xoá logo/watermark + sub gốc bằng ProPainter — ĐÃ GỠ TOÀN BỘ 2026-12-05 theo yêu cầu chủ repo (có vẻ lỗi), commit `a0db51e`. KHÔNG làm tiếp M5.
- [ ] P. Bảng review báo 'Dòng N: nội dung dịch đang để trống' + nhiều dòng cùng mốc thời gian (chủ repo báo 2026-12-05) — P1 xong ở Linux (test thuần + test tích hợp trên bản trích workflow), CHƯA chạy trên repo thật/Windows; xem mục P
- [ ] S. Trạng thái máy + tự khởi động VoiceStudio + nút trạng thái (yêu cầu 2026-12-05) — S1–S4 xong ở Linux, CHƯA chạy Windows/VoiceStudio thật; xem mục S
- [ ] T. Giọng lồng trễ dần ~3 phút ở video dài (thấy trong log 2026-12-05) — CHƯA sửa, chờ chủ repo chọn hướng; xem mục T
- [ ] U. Luồng mới: dựng một lần, chỉnh nhiều lần, render một lần; tab Biên tập phải KHỚP video xuất — CHỈ CÓ PLAN (2026-12-05), CHƯA CODE; việc kế tiếp U1; xem mục U và PLAN_LUONG_MOI.md

## Chi tiết từng phần

### U. Luồng mới: dựng một lần, chỉnh nhiều lần, render một lần (2026-12-05) — CHỈ CÓ PLAN, CHƯA CODE (nội dung = PLAN_LUONG_MOI.md)

Nhánh: `feature/ai-translate-timeline-rework`. Quy tắc như PROGRESS.md: plan trước code sau, mỗi bước nhỏ xong + test thật pass → 1 commit `[Un]`, cập nhật PROGRESS.md trước khi dừng.

#### Mục tiêu (chủ repo quyết định 2026-12-05)
Dựng một lần, chỉnh nhiều lần, render một lần: sau khi dịch xong thì tạo giọng từng câu, mở tab Biên tập với đủ video + sub + clip giọng để chỉnh hết (cả giọng), mọi thay đổi chỉ làm lại phần bị đổi; bước nặng (che sub, ghi sub, trộn giọng, mã hóa) chạy lúc Xuất.

#### RÀNG BUỘC BẮT BUỘC: tab Biên tập và video xuất phải KHỚP
- Vị trí, cỡ chữ, ngắt dòng sub trong tab Biên tập phải theo đúng hình học libass như video xuất (đã có hàm dùng chung từ K2: `subtitle_burner.project_layout_to_frame` / `build_burn_force_style`; mọi chỗ mới phải dùng lại, KHÔNG tự tính riêng).
- Vùng che (dải mờ/đen, ô đen đầu khung) khi dời sang bước Xuất: tab Biên tập phải cho thấy đúng kết quả sẽ xuất. Qt không vẽ lại được blur của FFmpeg → dùng khung dựng bằng chính filter của FFmpeg (nút 'Khung thật', K4) và/hoặc lớp phủ có ghi rõ là xấp xỉ.
- Thời gian clip giọng trong editor = thời gian trong video xuất (cùng một hàm dựng timeline; không có hai cách tính).
- Nghiệm thu: test golden — dựng khung từ editor và khung từ file xuất tại cùng mốc thời gian, so sánh vị trí sub + vùng che (sai số cho phép ghi rõ). Chưa có test này pass thì chưa được báo 'khớp'.

#### Thứ tự làm (mỗi mục độc lập dùng được, quay lại được)
- [ ] U1 (= R1). Sửa lỗi hình bị thay: `step1_prepare` chuyển (`shutil.move`, cùng ổ đĩa nên chỉ đổi tên) `raw_video` tải về từ `output/_temp` vào thư mục output của chính video đó (`video_goc.<đuôi>`), cập nhật `raw_video` trong checkpoint; video chọn từ file cục bộ giữ nguyên đường dẫn gốc. Kiểm tra `utils/render_preview.keep_original_video` (chưa đọc) để bước 4 không sao chép trùng/ghi đè sai. Test thật: 2 nguồn liên tiếp, video 1 dừng ở review, xử lý nguồn 2, tiếp tục nguồn 1 → hình vẫn đúng video 1; kèm mutation check (bỏ bước chuyển → test phải fail).
- [ ] U2 (= R2). Khi nạp checkpoint kiểm tra `raw_video`, `final_video`, `raw_audio` còn tồn tại; thiếu thì báo rõ và quay về bước phù hợp (hàm thuần + unit test).
- [ ] U3 (= R3). Bước 3 trả rỗng (video không có lời) → báo rõ thay vì 'HOÀN TẤT'.
- [ ] U4. Lưu giọng theo từng câu (mỗi câu một WAV, khóa `(nội dung, giọng, tham số)`); sửa một câu chỉ tạo lại câu đó. CẦN ĐỌC TRƯỚC: `src/modules/tts/audio_dubber.py` (hiện `render_dubbed_outputs` gom/dựng clip thế nào), `views/timeline_editor.py` (nút tạo lại giọng hiện làm gì).
- [ ] U5. Dời bước che sub (bước 4) về lúc Xuất; editor xem trên `video_goc` + khung thật. Đụng `workflow.step4_cover`, `process_video`, `timeline/export.py::export_timeline_project`.
- [ ] U6. Mở tab Biên tập sớm sau khi tạo giọng (cho phép mở khi mới có một phần giọng đối với video dài).
- [ ] U7. Test golden editor ↔ video xuất (ràng buộc ở trên) + chạy thật trên Windows.

#### Việc còn mở, KHÔNG nằm trong U (xem PROGRESS.md)
S5 (Windows), T (giọng trễ dần — luồng mới giúp thấy sớm nhưng chưa phải là bản sửa), I (Gemini thật), 'Test end-to-end cuối cùng', D7.

#### Chưa kiểm chứng
Chưa đọc `audio_dubber.py`, `timeline_editor.py`, `render_preview.py`, `srt_generator.py` → độ khó của U4–U6 là ước lượng. Hai điểm phụ (checkpoint không lưu tham số render; thời gian đã nhân offset/scale/speed ở bước 3) cần chủ repo chọn hướng, chưa sửa.

### S. Trạng thái máy, VoiceStudio tự khởi động, nút trạng thái (2026-12-05)
- [x] S1. GPU/VRAM đọc bằng `nvidia-smi` (toàn máy, luồng nền); torch chỉ là dự phòng (`components/machine_status.py`). Giả thuyết 'chưa đúng' = VRAM 0/8123 MB; chủ repo chưa nói rõ ô nào sai.
- [x] S2. `modules/tts/voicestudio_launcher.py`: tìm exe (đã chọn → VOICESTUDIO_DESKTOP_APP → registry → thư mục mặc định), mở với `--voicestudio-background`, bỏ biến môi trường mà run.bat trỏ vào dự án (HF_HOME, TEMP...).
- [x] S3. Gọi trước bước 7, nghe thử giọng, tạo lại giọng trên Timeline. Config `voicestudio_autostart` (True), `voicestudio_path`.
- [x] S4. Nút ở thanh bên (`views/voicestudio_status.py`), ô tick + nút chọn exe ở tab Lồng tiếng; tự nhớ đường dẫn từ VoiceStudio đang chạy.
- [ ] S5. Chủ repo thử trên Windows (xem 'Bước tiếp theo').
- Giới hạn: VoiceStudio đổi cổng (3900 bị chiếm) chỉ báo lỗi, app vẫn chỉ dùng 3900; chương trình khác chiếm 3900 sẽ bị hiểu là 'đang bận' và chờ 600s; VoiceStudio tắt giữa lúc đang lồng tiếng thì không tự mở lại; bản mở ngầm tự tắt khi để không ~10 phút (đọc từ mã VoiceStudio), nút sẽ về 'Chưa chạy'.

### T. Giọng lồng trễ dần ở video dài — CHƯA SỬA
Log chủ repo (cụm 1371–1384/4256): `slot -173s` → `-177s`. Đọc `audio_dubber.render_dubbed_outputs`: `start = max(target_start, cursor)`; slot âm lớn nghĩa là câu được đặt trễ khoảng chừng ấy so với phụ đề. Nguyên nhân: mỗi dòng một clip (E6) + không tăng tốc (B) nên phần tràn cộng dồn. Phụ đề trong timeline vẫn theo giờ gốc. Hướng có thể (cần chủ repo chọn, đụng quyết định B): tăng tốc nhẹ có giới hạn khi đang trễ; rút ngắn bản dịch; cho câu dùng khoảng lặng/gộp câu liền nhau.

### P. Bảng review không xuất được: 'Dòng N: nội dung dịch đang để trống' + nhiều dòng cùng mốc thời gian (chủ repo báo 2026-12-05)
Triệu chứng (ảnh chụp, video ~2h10): bấm 'Xuất file để dịch' → status 'Chưa xuất được · Dòng 4291: nội dung dịch đang để trống.'; bảng có các dòng 4304–4311 quanh 130:37–130:38 với bản dịch trống, nhiều dòng cùng mốc đầu (4307–4309 cùng 130:38.220; 4304 và 4305 cùng 130:37.260→130:37.310) và mỗi dòng dài đúng 0.050s.
Nguyên nhân (đọc code + số liệu từ ảnh; CHƯA mở checkpoint của chủ repo để đếm):
- Whisper: đoạn tức thời (start == end) hoặc không có chữ vẫn nằm trong kết quả nhưng bị xoá `text`, `tokens`, `words` (nhớ theo mã nguồn openai-whisper `transcribe.py`, CHƯA kiểm bằng bản cài của chủ repo). `whisper_engine._tighten_segment_timing` không loại chúng (không có từ hợp lệ thì trả nguyên đoạn).
- `workflow._apply_subtitle_timing` ép `end = max(start + 0.05, ...)` → mọi đoạn dài 0 thành đúng 50ms và nhiều đoạn chồng cùng một mốc (khớp ảnh: 130:37.260→130:37.310 = 0.050s). Đã khóa bằng test.
- `translator.translate`: đoạn trống không có chữ để dịch nên `vi or orig` = '' → `segs_vi` có `text == ''`.
- `review_table.rows_to_segments` báo lỗi ở dòng trống đầu tiên (4291) và từ chối cả danh sách → chặn cả 'Xuất file để dịch' lẫn 'Tiếp tục xử lý' (cùng hàm). Nếu lọt qua, đoạn trống còn thành khối SRT trống / lượt TTS trống.
- [x] P1. `src/utils/segment_filter.py::drop_junk_segments/has_words` (bỏ đoạn không có chữ cái/chữ số: trống, khoảng trắng, chỉ dấu câu/ký hiệu như '…', '♪'; các đoạn còn lại giữ nguyên từng trường). `workflow.step3_translate` lọc đầu vào trước khi dịch (log `Bo qua N doan khong co chu ...`, không gọi dịch cho đoạn trống). `workflow._find_checkpoint` lọc `segs_vi` khi đọc checkpoint cũ → `load_pending_segments` và `process_video` đều sạch, KHÔNG phải chạy lại Whisper cho video 2 giờ (file checkpoint trên đĩa chỉ được ghi lại khi bấm Tiếp tục hoặc khi `process_video` lưu bước kế tiếp). KHÔNG đổi `rows_to_segments`: ô bản dịch do người dùng tự xoá trắng vẫn báo lỗi rõ.
  - Test (Linux, 2026-12-05): `tests/test_segment_filter.py` (11) chạy với code thật; mutation 7/7 bị bắt. `tests/test_drop_junk_segments_flow.py` (12) chạy trên BẢN TRÍCH nguyên văn các hàm của `workflow.py`, `review_table.py`, `text_utils.py` (sandbox không có mạng để clone repo): trước khi sửa 5 test fail, sau khi sửa 23/23 pass; bỏ bản sửa thì tái hiện đúng thông báo 'Dòng 2: nội dung dịch đang để trống.'; mutation 6/6 bị bắt. Lưu ý khi chạy mutation: ghi đè file nhiều lần trong cùng một giây với cùng kích thước làm bytecode cũ cho kết quả sai → dùng `PYTHONDONTWRITEBYTECODE=1` / `python -B`.
  - CHƯA chạy trên repo thật: import `src.modules.workflow` thật cần stub torch/whisper như các test khác. Pyflakes/PySide chưa chạy cho patch này.
- [ ] P2. Chủ repo chạy trên Windows: (a) `venv\Scripts\python.exe -m unittest tests.test_segment_filter tests.test_drop_junk_segments_flow tests.test_workflow_checkpoint tests.test_review_table`; (b) đếm đoạn trống trong checkpoint hiện tại: `venv\Scripts\python.exe -c "import json,sys; s=json.load(open(sys.argv[1],encoding='utf-8'))['segs_vi']; print('trong:', sum(1 for x in s if not x['text'].strip()), '/', len(s))" output\<thư mục video>\pipeline_checkpoint.json` (số này xác nhận hoặc bác giả thuyết Whisper); (c) mở app, dán đúng nguồn, bấm 'Xử lý video' → bảng review không còn dòng trống → 'Xuất file để dịch' chạy được.
- Giới hạn đã biết: (1) ô bản dịch người dùng tự xoá trắng vẫn báo lỗi (cố ý). (2) Chỉ bỏ đoạn, CHƯA ngăn Whisper sinh ra chúng (nguyên nhân gốc nằm trong Whisper, cần số liệu từ checkpoint). (3) `translation_progress` lưu dở từ lần chạy TRƯỚC bản vá có thể lệch chỉ số sau khi lọc (chỉ gặp nếu nâng cấp giữa lúc đang dịch dở). (4) Đoạn có chữ nhưng thời gian 0 (hiếm, Whisper vốn xoá chữ ở đoạn tức thời) không bị đụng tới.

### O. Tiến độ bước 2 (Whisper) trong Nhật ký (2026-12-05) — code xong, chờ Windows
- [x] `utils/progress.py`, `whisper_engine._whisper_progress`, tiến độ theo đoạn trong `vocal_isolator`. Test `tests/test_step2_progress.py`. Commit `6f63e9f`.
- [ ] Chủ repo xác nhận trên Windows.

### N. Bôi đen mép trên video để che logo (yêu cầu 2026-12-05) — DONE
- [x] `cover_band.top_box_from_percent`, `render_clean_video(top_box)`, `step4_cover/process_video(top_box_pct)`, xem trước, giao diện + config `top_box_*` (mặc định tắt, dải full ngang cao 8%). Test `tests/test_top_box.py` (10). Commit `a066173`.
- [x] Chủ repo báo 'test ok' (2026-12-05, không kèm log).
- [x] N2. Chữ trên ô đen (mặc định 'LIKE AND SUBSCRIBE', từ cuối trên nút đỏ): `utils/top_box_text.py` (Pillow) + overlay ffmpeg; xem trước + ô nhập, config `top_box_text`. Test `tests/test_top_box_text.py` (8). Commit `463a2b9`.
- [ ] N2 chủ repo chạy thật trên Windows.

### L. Gộp tab 'Xem trước' vào 'Biên tập video' + lưu thiết lập (2026-12-05) — DONE
- [x] L1. Tự lưu thiết lập khi đổi và khi đóng app; nhớ Snap/Ripple/Hiện phụ đề.
- [x] L2. Một tab 'Biên tập video'; thiết lập vùng che ở cột phải, cửa sổ 'Xem vùng che', nút 'Mở thư mục output'.
- [x] L3. Chỉ dựng ảnh FFmpeg khi cửa sổ xem vùng che đang mở (sửa test phát video fail trên Windows).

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

### J. Nhận diện sub gốc chuẩn để làm mờ đúng (yêu cầu 2026-12-05) — ĐÃ ĐỔI HƯỚNG, plan J1–J6 dưới đây KHÔNG còn làm (xem 'Bước tiếp theo')
Yêu cầu của chủ repo: app nhận diện sub gốc chuẩn hơn để vùng làm mờ trùng đúng chỗ + đúng lúc chữ sub gốc hiện trong video.
Nhánh: `feature/ai-translate-timeline-rework`. File liên quan: `src/modules/workflow.py` (`step4_cover`, `_retime_cover_events`, `_apply_subtitle_timing`), `src/modules/video_processing/subtitle_detector.py` (`detect_sub_events`, `_analyze_sub_band`, `_merge_sub_events`), `src/modules/video_processing/video_encoder.py` (`render_clean_video`, `_build_blur_filter`, `_blur_zone_filter`, `_build_enable_expr`, `_MAX_BETWEEN_TERMS=60`).

**Nguyên nhân nghi ngờ — đọc từ code (2026-12-05), CHƯA chạy test xác nhận; xếp theo mức tác động:**
- J-a. `step4_cover` gọi `detect_sub_events` rồi `_retime_cover_events(detected_events, segs_vi)`: hàm này BỎ khoảng thời gian detect được, thay bằng thời gian từng câu dịch ±0.04s (chỉ giữ lại 1 dải dọc = median top/bottom). Nghĩa là app che theo lúc NGƯỜI NÓI/câu dịch, không phải lúc sub gốc thật hiện. Sub gốc hiện lệch lời nói, hoặc có chữ mà không có lời (tiêu đề, phụ đề cứng không có thoại) → không được che đúng. Câu `ratio_fallback` (thời gian ước lượng) càng lệch.
- J-b. Lệch trục thời gian khi `video_speed != 1`, `subtitle_offset_sec != 0` hoặc `subtitle_timing_scale != 1`: `segs_vi` đã qua `_apply_subtitle_timing` (chia speed, nhân scale, cộng offset), còn `enable='between(t,..)'` trong `render_clean_video` chạy TRƯỚC `setpts=PTS/speed` nên `t` là thời gian của video GỐC. Khoảng che bị lệch theo các tham số đó.
- J-c. `_build_enable_expr` trả `None` khi có hơn 60 khoảng → `_blur_zone_filter` làm mờ TOÀN THỜI GIAN (comment trong code ghi "chất lượng tương đương"). Với video dài, gần như luôn rơi vào nhánh này → dải dưới mờ cả lúc không có sub.
- J-d. Chỉ 1 dải che cho cả video: `render_clean_video` lấy median top/bottom của mọi event rồi ghi đè lên tất cả (`normalized_events`), dải luôn full chiều ngang. Sub đổi vị trí (trên/dưới), 1 dòng/2 dòng khác chiều cao đều dùng chung một dải.
- J-e. Detector yếu: `_analyze_sub_band` chỉ nhìn 40% dưới khung, dựa vào độ sáng trung bình theo hàng + gradient hàng (không phân biệt chữ với vật sáng/cảnh sáng), ngưỡng cứng (cụm ≥4 hàng, dải 18px..28% chiều cao), không xét ổn định theo thời gian ngoài việc gộp mẫu liền kề, không có thông tin trục ngang.

**Kế hoạch (thứ tự làm; mỗi mục xong + test pass → 1 commit, message ghi `[J0]`, `[J1]`…):**
- [x] J0. (DONE Linux + Windows 2026-12-05; xem 'Số đo MỐC J0' ngay dưới) Bộ dữ liệu thử + thước đo, TRƯỚC khi sửa gì: tạo video giả bằng ffmpeg (nền gradient 640x360 và 360x640 dọc; sub gốc ghi bằng filter `subtitles` ở các khoảng biết trước, vd 2–4s và 7–9s; các ca: sub dưới, sub trên, nền sáng, 1 dòng/2 dòng). Hàm `score_detection(events, truth)` trả recall/precision theo thời gian + IoU dải dọc. Chạy detector HIỆN TẠI, ghi số đo vào mục này làm mốc. File gợi ý: `tests/test_sub_detection.py` + helper tạo video trong `tests/`.
- Số đo MỐC J0 (2026-12-05, Linux, ffmpeg 6.1.1, font thay thế; CHƯA đo trên Windows/Arial; detector CHƯA sửa). Chạy: `venv\Scripts\python.exe -m unittest tests.test_sub_detection -v` (bảng in ở cuối):
  | case | recall | precision | IoU | missed | extra | events | dải chữ thật -> dải event |
  |---|---|---|---|---|---|---|---|
  | bottom_1line_dark 640x360 | 0.995 | 0.913 | 0.781 | 0 | 0 | 2 | (312,336) -> (311,342) |
  | bottom_2lines_dark 640x360 | 0.995 | 0.913 | 0.807 | 0 | 0 | 2 | (287,332) -> (286,342) |
  | top_1line_dark 640x360 | 0.000 | 1.000 | 0.000 | 2 | 0 | 0 | (27,51) -> KHÔNG CÓ event |
  | bottom_1line_bright 640x360 | 0.995 | 0.913 | 0.692 | 0 | 0 | 2 | (311,337) -> (305,343) |
  | portrait_bottom_dark 360x640 | 0.995 | 0.913 | 0.765 | 0 | 0 | 2 | (573,599) -> (574,606) |
- Số đo MỐC J0 trên Windows (2026-12-05, chủ repo chạy `venv\Scripts\python.exe -m unittest tests.test_sub_detection_fixtures tests.test_sub_detection tests.test_sub_detection_scoring -v`: 18 test OK trong 4.3s). Khác Linux: bottom_1line_dark IoU 0.735 (event (310,343)), bottom_2lines_dark IoU 0.780 ((285,343)); các ca còn lại trùng Linux (recall 0.995, precision 0.913, missed/extra 0; bottom_1line_bright IoU 0.692; portrait_bottom_dark IoU 0.765); top_1line_dark vẫn KHÔNG có event (missed 2/2, dải thật (28,51)). Kết luận Linux giữ nguyên trên Windows: thời gian giống hệt, chỉ IoU lệch ≤0.05 do font Arial thật.
  Cách đọc: (1) sub ở dưới: đúng số đoạn, 0 missed/extra; precision 0.913 vì event dài hơn thật ~0.2s ở đuôi (4.19 so với 4.0; mỗi mẫu 0.2s được tính phủ cả khoảng kế tiếp, cộng nới 0.45*interval — suy từ code, chưa kiểm riêng); IoU 0.69–0.81 vì detector tự thêm lề top-6/bottom+10 nên IoU<1 là bình thường, chỉ dùng để SO SÁNH giữa các phiên bản detector. (2) sub ở TRÊN khung: detector không thấy gì (missed 2/2) — khớp J-e (chỉ quét 40% dưới); đây là ca duy nhất test KHÔNG assert đúng, J3 phải đổi nó. (3) Video giả sạch nên số đo này CHƯA chứng minh J-a..J-d (nằm ở bước che, làm ở J1/J2), chỉ chứng minh detector ở điều kiện dễ. (4) Đáp án dải dọc do ĐO từ khung có/không sub (không đoán theo font); dao động 1–2px giữa các lần dựng (đo thấy top 27 và 29).
  File: `tests/sub_detection_scoring.py` + `test_sub_detection_scoring.py` (J0a), `tests/sub_detection_fixtures.py` + `test_sub_detection_fixtures.py` (J0b), `tests/test_sub_detection.py` (J0c). Mutation: scoring 4/4 bị bắt, fixtures 3/3, detector 3/4 (mutant bỏ gộp event liền kề sống sót vì bước gộp thứ hai bù lại — tương đương với dữ liệu này).
- [ ] J1. Sửa J-a + J-b: che theo khoảng thời gian detect thật (thời gian video gốc), đệm ~0.1s, gộp khoảng sát nhau; chỉ rơi về thời gian của `segs` khi detect không ra gì, và khi đó phải quy ĐỔI NGƯỢC offset/scale/speed về thời gian video gốc. Test thật bằng ffmpeg: speed 1.0 và 1.25, frame trong khoảng sub → vùng chữ bị làm mờ (phương sai giảm rõ), frame ngoài khoảng → giữ nguyên; kèm mutation check.
- [ ] J2. Sửa J-c: bỏ nhánh "mờ cả video" khi >60 khoảng — chia thành nhiều tầng overlay (mỗi tầng ≤ ~40 `between`, luồng đã làm mờ dùng `split`) hoặc `-filter_complex_script`. Test 150 khoảng giả bằng ffmpeg thật: frame ngoài khoảng KHÔNG bị mờ. (`render_clean_video` đã có sẵn đường `-filter_complex_script` khi chuỗi >8000 ký tự.)
- [ ] J3. Nâng detector (J-e): trước hết xem `requirements.txt` đã có `opencv-python` chưa; ưu tiên cách không thêm model nặng — nhận dạng vùng chữ bằng cạnh/morphology, yêu cầu ổn định qua nhiều mẫu liên tiếp, quét cả nửa trên khi nửa dưới không có, trả thêm bbox theo trục ngang. Chốt thuật toán bằng chỉ số J0, KHÔNG chọn theo cảm giác. OCR (PaddleOCR/RapidOCR…) chỉ xét nếu heuristic không đạt chỉ số; vì thêm dependency nặng nên cần chủ repo quyết định riêng.
- [ ] J4. Nhiều dải (J-d): nhóm event theo dải dọc, `render_clean_video` che đúng từng nhóm. Giữ nguyên các khóa `subtitle_top_y/bottom_y`, `cover_top_y/bottom_y` trong `render_meta.json` (nhóm chính) vì tab Xem trước, `burn_subtitle` và tab Chỉnh lồng tiếng đang đọc.
- [ ] J5. (TÙY CHỌN, cần chủ repo duyệt) chỉ che đúng bề ngang chữ + lề thay vì full chiều ngang.
- [ ] J6. Chủ repo chạy thật trên Windows với video từng bị che sai (xem "Cần chủ repo xác nhận" ở Bước tiếp theo).
Ràng buộc: phần K phụ thuộc J (vị trí sub Việt mặc định tính từ `subtitle_bottom_y` do detector ghi vào `render_meta.json`) → J càng đúng thì vị trí mặc định của sub Việt càng đúng.

### K. Tab Chỉnh lồng tiếng — chỉnh lên/xuống sub Việt, KHỚP 100% video xuất (yêu cầu 2026-12-05) — MỚI CÓ PLAN, CHƯA CODE
Yêu cầu của chủ repo: tab Chỉnh lồng tiếng thêm chỉnh lên/xuống sub Việt; nhất định phải chuẩn với video sau khi xuất.
Nhánh: `feature/ai-translate-timeline-rework`. File liên quan: `src/views/timeline_editor.py` (`SubtitleOverlayLabel`, `_layout_sub_overlay`, `set_subtitle_style`, `load_path`, `export`, `ExportWorker`), `src/modules/video_processing/subtitle_burner.py` (`compute_subtitle_layout`, `burn_subtitle`), `src/timeline/export.py::export_timeline_project`, `src/helpers/preview_helpers.py::render_local_preview_composite`, `src/qt_app.py` (`preview_margin`, `_sync_timeline_subtitle_style`).

**Hiện trạng:** ô "Lệch vị trí phụ đề" (`preview_margin`, config `subtitle_margin_px`) chỉ nằm ở tab Xem trước; tab Chỉnh lồng tiếng chỉ nhận giá trị đó qua `_sync_timeline_subtitle_style`, tự nó chưa có ô chỉnh. Sub trong tab Chỉnh là `QLabel` vẽ bằng Qt, còn video xuất do libass vẽ → hai bên tính toán khác nhau. Tab Xem trước thì dùng khung FFmpeg thật nên khớp video xuất.

**ĐÃ ĐO (2026-12-05, Linux, ffmpeg 6.1.1, đúng cách `burn_subtitle` gọi: SRT + `subtitles=` + `force_style`, nền đen, Outline=0/Shadow=0):**
| Video | FontSize | MarginV | Kết quả đo |
|---|---|---|---|
| 1920x1080 | 32 | 50 | chữ cao 76px (7.0% chiều cao), khoảng cách tới đáy 209px (19.4%) |
| 540x960 | 28 | 50 | chữ cao 59px (6.1%), cách đáy 184px (19.2%) |
| 1080x1920 | 57 | 50 | "TEST SUB" bị ngắt nhiều dòng, khối chữ cao 621px (32%), cách đáy 402px (20.9%) |
→ KẾT LUẬN: libass hiểu `FontSize` và `MarginV` theo hệ PlayResY=288 của SRT (nhân `chiều_cao_video/288`), KHÔNG phải pixel video. Trong khi `_layout_sub_overlay` (Qt) coi cỡ chữ là pixel video rồi chỉ co theo tỉ lệ khung xem → chữ + khoảng cách đáy trong tab Chỉnh nhỏ hơn video xuất cỡ `h/288` lần (≈3.75x ở 1080p, ≈6.7x ở video dọc 1920). Đơn vị "px" của ô "Lệch vị trí phụ đề" cũng là đơn vị /288 này (mỗi bước 4 "px" ≈ 15px thật ở 1080p, ≈27px thật ở 1920).
Hệ quả phụ: công thức tự động `font_size = h*0.030*scale` (khi "Cỡ chữ = 0") được viết như thể là pixel, nên chữ tự động ra to hơn dự định `h/288` lần (video dọc 1080x1920 ra chữ rất to). Có thể chủ repo đang chỉnh "Cỡ chữ" thủ công để bù — cần hỏi trước khi đổi.

**Lỗi/nghi vấn khác — đọc từ code, chưa test:**
- K-b. [ĐÃ SỬA ở K1, 2026-12-05 — còn mục 'ĐÃ ĐO' bên dưới nói về nguyên nhân gốc] `step5_export` ghi `render_meta.json` với khóa `video_width`/`video_height`, nhưng tab Chỉnh đọc `video_w`/`video_h` (`_layout_sub_overlay`, `load_path`) → KHÔNG BAO GIỜ khớp. `src_h` rơi về kích thước khung đang phát; khung đang phát là proxy 480p (`ensure_preview_proxy`, và `VideoPreviewWidget._on_video_frame` ghi đè `_video_size` bằng kích thước khung proxy) → `compute_subtitle_layout` bị gọi với chiều cao proxy trong khi `subtitle_top_y/bottom_y` là pixel video gốc → margin tính sai.
- K-c. Ngắt dòng: Qt giới hạn rộng 88% khung; libass tự ngắt theo bề rộng khung trừ lề mặc định → số dòng có thể khác nhau.
- K-d. Font/màu: `burn_subtitle` cứng Arial, chữ trắng, viền đen. Tab Chỉnh có `subtitle_font_name/subtitle_color/subtitle_outline_color` (`set_subtitle_style`) nhưng `qt_app` không truyền và `burn_subtitle` không nhận → đổi font/màu ở tab Chỉnh sẽ không ra video xuất.
- K-e. [ĐÃ XÁC NHẬN + SỬA 2026-12-05] `save_app_config` ghi file từ bản đọc lại, không cập nhật `StudioWindow.config`; tick/bỏ tick sau khi mở app không có tác dụng khi xuất từ tab Chỉnh. Test tái hiện fail cả 2 chiều trước khi sửa. Commit `[K-e]`, test `tests/test_timeline_burn_flag.py`.
- K-f. Chỉnh vị trí chỉ có nghĩa khi xuất có ghi sub vào video (`burn_sub=True`); tab Chỉnh hiện không cho thấy xuất có ghi sub hay không.

- K-g. (CHỦ REPO BÁO 2026-12-05) Dòng sub Việt bị xuống dòng khi chữ còn ngắn, chưa hợp lý. CHƯA biết xảy ra ở đâu (video xuất / tab Xem trước / overlay tab Chỉnh lồng tiếng) và ở độ phân giải nào; CHƯA tái hiện; chưa đo cho đúng triệu chứng này. Giả thuyết đọc từ `subtitle_burner.py` (nhánh feature, HEAD fb610ef), xếp theo mức khả dĩ, KHÔNG được sửa theo cảm giác — phải loại trừ bằng số đo K8a/K8b (liên quan K-c):
  - g1. Chữ to hơn ý định: libass nhân `FontSize` với `h/288` (đã đo ở bảng trên), còn công thức tự động `h*0.030*scale` viết như pixel → bề ngang khung chứa ít chữ → ngắt sớm. Video dọc nặng nhất (đo: 1080x1920 FontSize=57, "TEST SUB" bị ngắt nhiều dòng, khối chữ 32% chiều cao).
  - g2. `force_style` trong `burn_subtitle` không đặt `MarginL`/`MarginR`/`WrapStyle` → libass dùng lề + kiểu ngắt dòng mặc định; app không kiểm soát được bề ngang tối đa của dòng. (Style hiện đặt: FontName, FontSize, PrimaryColour, OutlineColour, BackColour, Bold=1, Outline=2, Shadow=1, Alignment=2, MarginV.)
  - g3. File `file_sub_viet.srt` có thể đã chứa xuống dòng cứng (từ bước dịch/ghi SRT) — CHƯA đọc nơi ghi SRT; nếu có thì libass giữ nguyên dù dòng còn ngắn.
  - g4. Overlay Qt (tab Chỉnh) giới hạn 88% bề rộng khung nhưng cỡ chữ nhỏ hơn video xuất (đơn vị /288, K-b) nên số dòng ở hai nơi không thể giống nhau.
  - KẾT QUẢ XÁC MINH (2026-12-05, chủ repo): video xuất KHÔNG bị xuống dòng sớm, chỉ overlay trong tab Chỉnh lồng tiếng bị → g1–g3 (phía libass/SRT) hạ mức khả dĩ xuống rất thấp (video xuất đi đường libass); nghi can chính nằm trong `timeline_editor.py`.
  - g5. (NGHI CAN CHÍNH — đọc từ `timeline_editor.py::_layout_sub_overlay` + `SubtitleOverlayLabel`, CHƯA tái hiện vì sandbox Linux không có PySide6) `QLabel` bật `setWordWrap(True)` rồi `setMaximumWidth(88% khung)` + `adjustSize()`: với label tự ngắt dòng, `sizeHint()` của Qt chọn bề rộng theo tỉ lệ khung 'cân đối' chứ KHÔNG phải 'rộng tối đa còn vừa', nên câu chưa dài vẫn bị chẻ 2 dòng; `paintEvent` vẽ trong `contentsRect()` với `TextWordWrap` nên chỉ bám theo bề rộng đó. Cách chứng minh: chạy script đo trên Windows (so `QLabel.width()` sau `adjustSize()` với `QFontMetrics.horizontalAdvance(text)` của chính câu đó); label hẹp hơn nhiều dù câu còn vừa khung → xác nhận g5.
  - KẾT QUẢ ĐO g5 (2026-12-05, sandbox Linux, PySide6 6.8.3 offscreen, đúng cách `_layout_sub_overlay` cũ: QLabel wordWrap + margin 4 + `setMaximumWidth(88%)` + `adjustSize()`): g5 ĐÚNG. Khung 640px, chữ 22px: câu 15 ký tự cần 222px nhưng label rộng 124px (trần cho phép 563px) → 2 dòng; câu 45 ký tự cần 552px, label 277px → 3 dòng. 12/12 ca đo đều ngắt sớm. (Ghi chú cũ 'sandbox Linux không có PySide6' là SAI: `pip install PySide6==6.8.3` chạy được, test Qt đo ngay ở sandbox.)
  - g6. (phụ, đã có ở K-b) `src_h` đọc khóa `video_h` không tồn tại nên rơi về chiều cao khung proxy 480p; cỡ chữ overlay không theo đơn vị /288 của libass nên chữ trong tab nhỏ hơn video xuất → không dùng được để so số dòng với video xuất.

**Kế hoạch (mỗi mục xong + test pass → 1 commit, message ghi `[K0]`, `[K1]`…):**
- [ ] K0. QUYẾT ĐỊNH ĐƠN VỊ (chờ chủ repo, xem Bước tiếp theo). Mặc định nếu không có ý kiến = Phương án 1.
  - Phương án 1 (khuyến nghị): GIỮ đơn vị hiện tại → video xuất KHÔNG đổi, cài đặt cũ trong config vẫn đúng; chỉ sửa phần vẽ ở tab Chỉnh để theo đúng libass (nhân `h/288`). Tạo 1 hàm thuần (không Qt) dùng chung — gợi ý trong `subtitle_burner.py` — trả `font_size_ass`, `margin_v_ass`, `ass_scale = video_h/288`, từ đó suy ra pixel thật để vẽ. `burn_subtitle`, `render_local_preview_composite` và overlay Qt đều gọi hàm này.
  - Phương án 2: đổi sang pixel thật (ghi SRT thành ASS có `PlayResX/PlayResY` = kích thước video) → phải quy đổi `subtitle_margin_px`/`subtitle_font_size` đã lưu và video xuất sẽ khác hiện tại. Rủi ro cao hơn.
- [x] K1. DONE ở Linux 2026-12-05 (chờ Windows). Hàm thuần `src/utils/subtitle_overlay.py::resolve_source_video_size(meta, probed)`: ưu tiên `video_width/video_height` → khóa cũ `video_w/video_h` → kích thước probe → `None`; không bao giờ lấy từ khung đang phát. `TimelineEditor._probed_video_dims` gán trong `load_path` (reset mỗi lần load) từ `get_dims(self.video)`; `_layout_sub_overlay` dùng `resolve_source_video_size`, nếu `None` thì giữ fallback cũ (kích thước widget hoặc 720). KHÔNG đổi công thức/đơn vị (phần `h/288` là K2) nên video xuất không đổi. Test: `tests/test_source_video_size.py` (8 thuần) + `tests/test_timeline_overlay_source_size.py` (9 Qt offscreen, 4 ca đi qua `load_path` thật với video ffmpeg 320x180). Viết TRƯỚC, thấy FAIL trên code cũ đúng số dự đoán (cỡ chữ 30 thay vì 13; khoảng cách đáy 21px thay vì 33px). MUTATION (5): bỏ resolver trong layout → 4 fail; resolver ưu tiên probed trước meta → 3 fail; bỏ khóa `video_width/height` → 6 fail; `load_path` không gán probed → 2 fail; không reset probed → 1 fail. Toàn bộ test: 236 (219 cũ + 17 mới), tập lỗi TRÙNG baseline (đúng 5 lỗi môi trường cũ); pyflakes sạch. Ví dụ đã khóa bằng test: video 1080p, `subtitle_bottom_y=1000`, khung hiển thị cao 360 → khoảng cách tới đáy 33px (code cũ: 21px). Chạy Windows lần 1 (2026-12-05, chủ repo): 29/32 test pass nhưng 3 test `LoadPathSourceSizeTests` ERROR lúc dọn thư mục tạm (`PermissionError WinError 32` trên `raw.mp4`) — lỗi của fixture test, không phải của K1. Sửa ở K1c: `_dispose_editor` đợi thread `timeline-media-prep`, `playback.unload()`, `deleteLater` trước khi xóa thư mục; thêm `ignore_cleanup_errors=True` làm lưới an toàn. Chạy lại Windows sau K1c (2026-12-05, chủ repo): 32/32 test OK (`test_source_video_size`, `test_timeline_overlay_source_size`, `test_subtitle_overlay_fit`, `test_timeline_editor_ui`) → phần TEST của K1 xong trên Windows. Còn chờ chủ repo xác nhận bằng mắt trong app (Arial thật).
- [x] K3 (rút gọn). DONE ở Linux 2026-12-05 (chờ Windows). `TimelineEditor`: mục 'Phụ đề (S1)' thêm `sub_margin_spin` ('Nâng sub lên', -240..240, bước 4, dương = lên), `sub_fontsize_spin` ('Cỡ chữ', 0..96, 0 = 'Tự động'), nút `sub_style_reset_btn` ('Đặt lại vị trí & cỡ chữ'); signal `subtitleStyleEdited(font_size, margin_px)`; `_style_guard` chặn phát lại tín hiệu khi `set_subtitle_style` (giá trị từ tab Xem trước) cập nhật ô. `StudioWindow._on_timeline_subtitle_style_edited` đẩy giá trị sang `preview_font_size`/`preview_margin` (từ đó `_sync_timeline_subtitle_style` cập nhật config + editor; ô không đổi giá trị thì Qt không phát valueChanged nên không lặp vô hạn). Đồng bộ HAI CHIỀU, cùng khóa `subtitle_margin_px`/`subtitle_font_size`. Không làm chỉnh ngang/kéo-thả (quyết định chủ repo). Xuất video: `_export`/`ExportWorker` vốn đọc `_sub_font_size/_sub_margin_px` nên dùng đúng giá trị đang chỉnh (test kiểm `_sub_margin_px` bằng giá trị ô; CHƯA chạy xuất video thật). Chưa làm kiểu 'đổi ở tab Chỉnh rồi tự lưu config ra file': config chỉ ghi file khi bấm Xử lý như trước. Test: `tests/test_timeline_subtitle_style_controls.py` (11 Qt offscreen: 8 editor + 3 StudioWindow hai chiều), viết TRƯỚC (11 lỗi AttributeError) rồi pass. MUTATION (4): bỏ `_style_guard` → 1 fail; không nối signal ở StudioWindow → 1 fail; `set_subtitle_style` không cập nhật ô → 2 fail; Đặt lại không phát tín hiệu → 1 fail. Toàn bộ test: 247, tập lỗi TRÙNG baseline (5 lỗi môi trường cũ); pyflakes sạch.
- [x] K2. DONE ở Linux (chờ Windows; K0 = Phương án 1, giữ đơn vị cũ). K2a `230b614`: hàm hình học dùng chung `project_layout_to_frame` + `build_burn_force_style` trong `subtitle_burner.py` (force_style không đổi). K2b `c2ef4bb`: overlay Qt vẽ theo đơn vị libass h/288. (GHI BÙ: phiên trước commit nhưng chưa tick.)
- [x] K3. Làm theo bản rút gọn (xem dòng 'K3 (rút gọn)' ở trên); không làm kéo-thả, không lưu theo project.
- [x] K4. DONE ở Linux (chờ Windows). Nút `real_frame_btn` ('Khung thật') -> `TimelineEditor.show_real_frame` -> `timeline/export.py::render_export_preview_frame` (cùng `write_srt` + style của `burn_subtitle`), chạy luồng nền, hiện trong hộp thoại. CHỈ dựng khi bấm nút, chưa tự làm mới khi đổi vị trí. Test `tests/test_timeline_real_frame.py`.
- [ ] K5. MỘT PHẦN (Linux, chờ Windows). XONG: ô `TimelineEditor.burn_sub_check` đồng bộ hai chiều với `StudioWindow.burn`; `export` đọc đúng ô này (commit `[K5]`). XONG thêm (commit `b06e079`): sau khi xuất có ghi sub, hiện khung lấy từ CHÍNH FILE `burned_video` (`pick_verify_time_ms`, `extract_video_frame`, `ExportedFrameWorker`), test `tests/test_timeline_exported_frame.py`. CHƯA: font/màu (K-d).
- [x] K6. DONE ở Linux `4691e14`: `tests/test_subtitle_burn_golden.py` (ffmpeg/libass thật, 3 độ phân giải x 3 lề). Chạy lại 2026-12-05: pass. (GHI BÙ.)
- [ ] K7. (TÙY CHỌN, cần chủ repo duyệt) sửa công thức cỡ chữ tự động (chữ to quá mức khi "Cỡ chữ = 0") — đổi diện mạo mặc định của video xuất nên KHÔNG làm chung với K0–K6.

- [ ] K8. Sửa sub Việt xuống dòng sớm (K-g) — CHỈ CÓ PLAN (2026-12-05), chưa code. Thứ tự bắt buộc (mỗi bước 1 commit, message `[K8a]`…`[K8d]`):
  - [ ] K8a. (chỉ đọc, không sửa) Tìm nơi ghi `file_sub_viet.srt` (grep xuống dòng/`textwrap`/hàm ghi SRT trong `translator.py`, `workflow.py`, `utils/`) và nơi sub được đưa vào `burn_subtitle`/`render_local_preview_composite`; xem có chèn ngắt dòng cứng không → xác nhận hoặc loại g3. Ghi kết quả vào K-g.
  - [ ] K8b. (đo bằng ffmpeg thật, đúng cách `burn_subtitle` gọi) câu Việt dài ~15/30/45/60 ký tự (có dấu) ở 1920x1080, 1280x720, 1080x1920, cỡ chữ tự động và 1 cỡ thủ công; ghi vào K-g bảng: số dòng, bề ngang chữ / bề ngang khung; xác định câu nào bị ngắt dù chữ chỉ chiếm ≲85% bề ngang khung → quyết định g1/g2 nào đúng. Linux không có Arial nên so theo số dòng/tỉ lệ, không so pixel tuyệt đối.
  - [ ] K8c. (sửa, SAU K0 + K2) trong hàm hình học dùng chung của K0 thêm bề ngang tối đa của dòng (~90% bề ngang khung, con số chốt theo K8b) và đặt `MarginL`/`MarginR` tường minh trong `force_style`; chọn `WrapStyle` theo số đo K8b (không chọn theo cảm giác); overlay Qt (K2) dùng cùng giá trị để hai nơi ngắt dòng giống nhau; nếu g3 đúng thì bỏ ngắt dòng cứng khi ghi SRT (để libass tự ngắt). Nếu làm đổi diện mạo mặc định của video xuất (cỡ chữ/lề) → cần chủ repo duyệt, giống K7.
  - [ ] K8d. (test) mở rộng K6: câu ngắn phải ra 1 dòng ở cả 3 độ phân giải, câu dài hợp lý ≤ 2 dòng; kèm mutation check (bỏ `MarginL/MarginR` hoặc đổi hệ số → test phải fail).
  - [ ] K8e. Chủ repo chạy video/câu đã bị xuống dòng sớm trên Windows, so tab Xem trước / tab Chỉnh / file xuất.
- Quyết định của chủ repo (2026-12-05) về phạm vi tab Chỉnh lồng tiếng: (1) sub Việt CHỈ cần chỉnh LÊN/XUỐNG (mặc định đã căn giữa theo chiều ngang; KHÔNG làm chỉnh ngang, KHÔNG làm kéo-thả ngang); (2) thêm chỉnh CỠ CHỮ. → K3 rút gọn: 2 ô (Vị trí lên/xuống, Cỡ chữ) + nút Đặt lại, đồng bộ HAI CHIỀU với tab Xem trước qua `subtitle_margin_px` và `subtitle_font_size`; bỏ 'kéo-thả overlay'. Hai giá trị này đã được `ExportWorker`/`export_timeline_project` nhận sẵn (`subtitle_font_size`, `subtitle_margin_px`) nên xuất video dùng đúng giá trị đang chỉnh.
- [x] K8f. DONE ở Linux 2026-12-05 (3 commit `[K8f-1]`, `[K8f-2]`, `[K8f-3]` — xem `git log --oneline`; chờ Windows). Làm: `src/utils/subtitle_overlay.py` (hàm thuần `fitted_overlay_width`, `overlay_edge_padding`, `WRAP_SAFETY_PX=2`); `timeline_editor.py::SubtitleOverlayLabel.fit_to_width` (đo bằng `QFontMetricsF` + `math.ceil`, tự tính chiều cao bằng `boundingRect`, `setFixedSize`), `_text_rect()` thay `contentsRect()` trong `paintEvent`, `_layout_sub_overlay` bỏ `setMaximumWidth`+`adjustSize`. Test: `tests/test_subtitle_overlay_width.py` (8 pure) + `tests/test_subtitle_overlay_fit.py` (9 Qt offscreen, gồm test quét 10–60px). Test viết TRƯỚC và đã thấy FAIL trên code cũ (`2 != 1`). LỖI PHÁT HIỆN GIỮA CHỪNG: bản sửa đầu dùng `QFontMetrics.horizontalAdvance` (int, cắt phần lẻ) → label hẹp hơn chữ <1px → vẫn ngắt oan; đo 4 font × 51 cỡ × 4 câu = 816 ca: ngắt oan 401 ca (49%) với advance int, 0 ca với `ceil(QFontMetricsF)`. MUTATION: đưa lại `adjustSize()` → 3 test fail; đo int thay vì ceil → 49 ca con fail; RIÊNG bỏ `WRAP_SAFETY_PX` (giữ ceil) → test VẪN PASS, nghĩa là biên 2px chưa được test chứng minh cần (chỉ là lớp phòng thủ cho Arial/Windows mà sandbox không đo được). Toàn bộ test: 219, đúng 5 lỗi môi trường cũ (trùng tên với mốc trước khi sửa). Phần này CHỈ sửa overlay trong tab Chỉnh lồng tiếng; video xuất (libass) không đổi. Còn lệch đơn vị /288 và K-b (xem K1/K2) — K8f chưa chữa. (thay K8c khi g5 được xác nhận; K8c cũ chỉ còn dùng nếu K8b cho thấy video xuất cũng ngắt sớm) sửa overlay Qt: bỏ `adjustSize()` của label tự ngắt dòng; tự tính bề rộng = min(`QFontMetrics.horizontalAdvance(text)` + lề + viền, 88% khung), `setFixedWidth`, rồi tính chiều cao bằng `heightForWidth`; chỉ ngắt dòng khi 1 dòng thật sự không vừa 88% khung. Phần tính bề rộng tách thành hàm thuần (không Qt) để unit test; test Qt offscreen: câu ngắn → 1 dòng, câu dài → 2 dòng; kèm mutation check (đưa lại `adjustSize()` → test phải fail). Commit `[K8f]`.

### M. Xoá logo/watermark + sub gốc bằng ProPainter — ĐÃ GỠ (2026-12-05). Nội dung dưới đây chỉ là LỊCH SỬ, file/hàm được nhắc không còn trong code
Yêu cầu của chủ repo: thêm ProPainter vào plan để bỏ logo trong video (ảnh mẫu: tên kênh + logo bilibili ở góc trên phải).
Điều kiện dùng: logo mẫu là dấu ghi nguồn của người đăng, chỉ dùng cho video của chính mình hoặc đã được chủ kênh đồng ý. Tính năng TẮT mặc định.

Thông tin từ README ProPainter (đọc 2026-12-05, https://raw.githubusercontent.com/sczhou/ProPainter/main/README.md; CHƯA chạy thử):
- Giấy phép NTU S-Lab License 1.0: chỉ phi thương mại.
- VRAM fp16: 320x240 = 2G (50 khung) / 3G (80 khung); 640x480 = 6G / 7G; 720x480 = 7G / 8G; 1280x720 = 19G / 25G.
- Chạy: `python inference_propainter.py --video <video> --mask <mask>`, có `--width --height --fp16 --subvideo_length`.
=> Giả định máy có 8 GB VRAM (RTX 5060, cần xác nhận): KHÔNG đưa cả khung vào model; chỉ cắt ô quanh logo (<= 640x480), xử lý rồi dán lại.

Thứ tự làm (mỗi mục xong + test pass -> 1 commit `[M0]`, `[M1]`…):
- [ ] M0. BỎ QUA theo yêu cầu chủ repo (2026-12-05: "cứ cho logic vào app tôi sẽ test"). Việc đo VRAM đỉnh / thời gian mỗi phút video / so với FFmpeg `delogo` chuyển thành một phần của M5.
- [x] M1. `scripts/install_propainter.ps1` (commit `07ab0c4`; chủ repo chạy trên Windows 2026-12-05: clone, venv, pip, tải trọng số OK; bước kiểm tra GPU lỗi do `python -c` nhiều dòng, sửa ở `[M1b]`, CHƯA chạy lại): clone ProPainter vào `tools\ProPainter`, venv RIÊNG, PyTorch CUDA 12.8 (`--index-url .../whl/cu128`, RTX 50xx cần), cài requirements bỏ torch/torchvision + thêm `tqdm` (upstream `utils/download_util.py` import `tqdm` mà `requirements.txt` không ghi), tải 3 file trọng số vào `weights\` (tên đã đối chiếu với upstream), in `torch.cuda.is_available()` + arch. `tools/` vào `.gitignore`. **CHƯA CHẠY** (sandbox Linux không có PowerShell); chỉ kiểm tĩnh: file toàn ASCII, tên trọng số khớp upstream. Chưa biết: bản Python của máy chủ repo có cài được `torch` cu128 không; `pip install -r` có xung đột phiên bản không.
- [x] M2. `src/utils/inpaint_regions.py` (cc25d56): chia ô (≤512x256, chia hết 8, chồng 32px), mask, trọng số mép. `tests/test_inpaint_regions.py`.
- [x] M3. `src/modules/video_processing/propainter_runner.py` (0186f44, de4a663): cắt ô → chạy từng đoạn 240 khung → dán lại → ffmpeg overlay, giữ audio. `tests/test_propainter_runner.py` (bộ chạy giả + ffmpeg thật). Đã đối chiếu với upstream `inference_propainter.py` (2026-12-05): `--video` nhận thư mục khung, `--mask` nhận 1 ảnh (lặp cho mọi khung), `--output` → `<output>/<tên thư mục>/frames/*.png` với `--save_frames`, `--fp16`, `--subvideo_length`, `--width/--height` đều có thật; mask bị nới thêm `--mask_dilation` mặc định 4px.
- [x] M4. Nối vào app (4 commit): `[M4a-1]` `src/utils/logo_removal.py::build_removal_boxes/resolve_propainter_dir` (2bf2ba1); `[M4a-2]` `workflow.step4_cover(logo_box_pct, propainter_dir, inpaint_runner)` + `process_video` truyền xuống (19cef83); `[M4b-1]` `preview_helpers.render_local_preview_composite(logo_pct=...)` vẽ viền đỏ ô logo, viền cam dải sub khi chọn chế độ ProPainter (f2f06da); `[M4b-2]` giao diện + config (913738c); `[M4a-3]` bỏ import thừa trong test (bd25834).
  - Hành vi: ProPainter chạy TRƯỚC che sub, trên bản sao `raw_video` → `out_dir\_inpaint_tmp.mp4` (xoá sau khi xong); `video_goc` vẫn là video gốc còn logo. Lỗi ProPainter (chưa cài, hết VRAM, lỗi model) KHÔNG làm hỏng lượt xử lý: log dòng `⚠ ProPainter không chạy được...` rồi chạy tiếp như chưa xoá; riêng chế độ `propainter` (xoá dải sub) lỗi thì rơi về `blur` để sub gốc vẫn bị che.
  - Giao diện (tab 'Biên tập video', mục 'Vùng che & phụ đề gốc'): checkbox 'Xoá logo bằng ProPainter (chậm, cần cài)' TẮT mặc định + 4 ô % (cách trái/cách trên/rộng/cao, mặc định 78/2/20/8 = góc trên phải); combo 'Cách che' có thêm 'Xoá sub gốc bằng ProPainter (rất chậm)' (dùng đúng dải đang chỉnh bằng 2 ô 'Dải mờ cách đáy'/'Độ cao dải mờ'). Config: `logo_remove_enabled`, `logo_box_{x,y,w,h}_pct`, `propainter_dir` (mặc định `tools/ProPainter`, đường tương đối tính từ gốc dự án; chưa có ô trên giao diện, sửa trong `config.json`).
  - Test (Linux, ffmpeg 6.1.1, bộ chạy giả): `tests/test_logo_removal.py` 10, `tests/test_step4_inpaint.py` 7 (ô logo bị vá + ngoài ô không đổi, `video_goc` giữ nguyên, meta dải ở chế độ propainter, lỗi chỉ cảnh báo, rơi về blur, chưa cài, không bật thì không gọi runner), `tests/test_preview_logo_box.py` 4, `tests/test_logo_removal_ui.py` 9. MUTATION: 4 mutant ở workflow + 2 ở preview + 4 ở UI/config đều bị bắt (1 mutant ban đầu sống sót — bỏ `logo_check` khỏi autosave — đã thêm test riêng rồi bị bắt). Toàn bộ 395 test: đúng 5 lỗi môi trường cũ (`test_all_tabs_ui::test_tab3...`, `test_timeline_media` x3, `test_qt_app::test_open_output...`). pyflakes: không cảnh báo mới do M4.
- [x] M3c. LỖI THẬT từ lần chạy đầu trên Windows (2026-12-05): `FileNotFoundError ... r0_t0\\in` vì `ProPainterRunner` chạy `subprocess.run(cwd=thư mục ProPainter)` nhưng truyền `--video/--mask/--output` dạng đường dẫn TƯƠNG ĐỐI tính từ gốc dự án. Sửa: `build_propainter_command` đổi python/script/3 đường dẫn sang `.absolute()` (commit `eaa1c88`). Test `tests/test_propainter_abs_paths.py` (chdir thật; fail khi bỏ bản sửa, pass sau) + sửa `test_propainter_runner::test_command_has_expected_flags`. Linux: 55 test OK. CHƯA chạy lại trên Windows; chưa biết ProPainter chạy tiếp được không (VRAM, chất lượng) vì mới tới bước gọi lệnh.
- [x] M3d. LỖI THẬT lần 2 trên Windows (2026-12-05): sau M3c đã tìm thấy thư mục nhưng `cv2.imread` trong ProPainter báo `can't open/read file` vì đường dẫn chứa tên thư mục output tiếng Trung (`《我的两只猫...》`); OpenCV Windows không mở được đường dẫn không-ASCII. Sửa: `ProPainterRunner.__call__` copy khung + mask sang thư mục tạm ASCII (`tempfile.gettempdir()`, nếu không ASCII thì `tools\\ProPainter\\_stage`), chạy ProPainter ở đó rồi `collect_propainter_frames` về `out_dir`. Test `tests/test_propainter_ascii_stage.py` (fail trước khi sửa). Linux 56 test OK; CHƯA chạy lại trên Windows.
- M5. HUỶ (tính năng đã gỡ).
Câu hỏi còn mở: VRAM thực của máy; logo có đứng yên một chỗ suốt video không (Bilibili đôi khi đổi vị trí).

## Test end-to-end cuối cùng (chỉ làm sau khi A,B,C,D đều DONE)
- [ ] Chạy video thật, enable_dub=True, review_before_dub=True → xác nhận dừng đúng chỗ, bảng review hiện đúng, tiếp tục chạy hết
- [ ] Chạy lại với review_before_dub=False → xác nhận chạy 1 lèo không dừng
- [ ] Chạy video không bật enable_dub → sang tab Chỉnh lồng tiếng bấm Tải → xác nhận thông báo lỗi rõ ràng
- [ ] Xác nhận dub_timeline.json tạo đúng, tab Chỉnh lồng tiếng load được, không còn "im lặng"
- [ ] Xác nhận audio lồng tiếng không tự tua nhanh

## Bước tiếp theo (CẬP NHẬT MỖI LẦN DỪNG — ghi cụ thể, người/phiên sau đọc là làm được ngay)

**CẬP NHẬT 2026-12-05 (phiên lập plan U, nền `919a33b`). CHƯA có dòng code nào của U. Khối này là việc hiện hành; các khối bên dưới vẫn còn hiệu lực ở điểm không trùng.**
1. Quyết định của chủ repo: đi dần tới luồng mới (mục U), làm lần lượt U1 → U7, tab Biên tập và video xuất phải khớp. Việc kế tiếp: **U1**.
2. U1 sau khi đọc `utils/render_preview.py::keep_original_video`: bước 4 tạo `video_goc.<đuôi>` bằng hard link từ `raw_video` nên TỪ BƯỚC 4 video đã an toàn; lỗ hổng chỉ nằm giữa bước 1 và bước 4 (video chờ ở điểm dừng review trong `output/_temp` dùng chung, bị `ytdlp_wrapper.clean_stale_downloads` xoá/ghi đè khi xử lý link khác, hoặc bị `shutil.rmtree(_temp)` khi link khác xong). Sửa: trong `workflow.step1_prepare`, với video tải về, `shutil.move` `raw_video` sang `out_dir/video_goc.<đuôi>` (dùng hằng `ORIGINAL_STEM`), trả đường dẫn mới để checkpoint lưu; `keep_original_video` thấy `samefile` nên trả về luôn, không cần sửa. Video chọn từ file cục bộ giữ nguyên.
3. Test viết TRƯỚC (`tests/test_step1_keeps_video.py`): giả `download` ghi 'V1' rồi 'V2' vào cùng `_temp/raw_video.mp4`; gọi `step1_prepare` 2 lần với 2 tiêu đề khác nhau; `raw_video` của lần 1 phải nằm trong output của nó và còn 'V1'. Mutation: bỏ bước chuyển → test phải fail.
4. Cần môi trường chạy được test (repo cục bộ trong sandbox: upload zip repo bỏ `venv`/`output`/`tools`, hoặc bật mạng sandbox để clone). Sandbox phiên này không có mạng, connector GitHub chỉ-đọc (ghi trả 403) → giao bằng patch/script, chủ repo tự áp.
5. Ghi nhận, chưa sửa: thư mục output đặt tên `tiêu đề_ngàyGiờPhút` nên 2 lần xử lý cùng tiêu đề trong cùng một phút sẽ trùng thư mục.

**CẬP NHẬT 2026-12-05 (phiên S, nhánh `feature/ai-translate-timeline-rework`, nền `38b90e5`). Không có code dở. Khối này là việc hiện hành.**
1. Giao bằng patch: `git checkout feature/ai-translate-timeline-rework`, `git pull`, `git am --keep-non-patch 00*.patch`.
2. S5 trên Windows: `venv\Scripts\python.exe -m unittest tests.test_voicestudio_launcher tests.test_voicestudio_autostart_wiring tests.test_voicestudio_status_ui tests.test_machine_status`; tắt VoiceStudio → mở app → bấm nút ở thanh bên (hoặc 'Nghe thử giọng') → VoiceStudio mở ngầm, nút chuyển 'Đang chạy'; so VRAM với Task Manager. Nếu không tự tìm được exe thì gửi đường dẫn cài đặt.
3. Linux: 415 test (2 skip), 5 lỗi môi trường cũ (trước khi sửa cũng đúng 5). Thử tự khởi động với tiến trình VoiceStudio GIẢ trên cổng 3900: pass.
4. Mục T: hỏi chủ repo chọn hướng trước khi code.

**CẬP NHẬT 2026-12-05 (phiên P, nhánh `feature/ai-translate-timeline-rework`, nền `7c42146`). Không có code dở. Khối này đứng TRƯỚC khối phiên O ngay bên dưới; việc chờ Windows ở các khối dưới vẫn còn.**
1. Giao bằng patch (sandbox không push được và không có mạng để clone): `git checkout feature/ai-translate-timeline-rework`, `git pull`, `git am --keep-non-patch 0001-*.patch 0002-*.patch`. Nếu PROGRESS.md xung đột (bạn đã sửa sau `7c42146`): `git am --abort`, rồi chỉ áp patch code (0001) và bảo phiên sau ghi PROGRESS.
2. Dùng ngay cho lần chạy video 2 giờ đang dở: sau khi áp patch, mở lại app, dán đúng nguồn video, bấm 'Xử lý video' (checkpoint đang ở bước 3 → vào thẳng bảng review, đã bỏ dòng trống) → 'Xuất file để dịch' / 'Tiếp tục xử lý'. KHÔNG xóa checkpoint hay thư mục output (sẽ phải chạy lại Whisper).
3. Làm các mục P2 (a)(b)(c) ở mục P rồi báo kết quả.
4. Việc kế tiếp nếu muốn, CHƯA làm: tìm nguyên nhân Whisper sinh nhiều đoạn tức thời ở cuối audio (xem `whisper_engine._run_transcription`; hướng thử: `hallucination_silence_threshold`, cắt đuôi im lặng) — cần số liệu từ checkpoint của chủ repo. Bản vá hiện tại chỉ bỏ chúng sau khi sinh ra.

**CẬP NHẬT 2026-12-05 (phiên O, commit `6f63e9f`). Không có code dở. Khối này là việc hiện hành; việc chờ Windows của N2 vẫn còn.**
1. O xong ở Linux: 361 test (2 skip vì cần torch thật), cùng 5 lỗi môi trường cũ. Với torch + whisper thật (CPU, model tí hon trọng số ngẫu nhiên) 9/9 test `tests.test_step2_progress` pass và `step2_transcribe` in tiến độ 0% -> 100%. Chưa chạy với model thật/GPU/Windows; HDemucs mới thử bằng model giả.
2. Chủ repo: `git pull`, xử lý video, xem tab Nhật ký ở bước 2; `venv\Scripts\python.exe -m unittest tests.test_step2_progress`.
3. Hạn chế: Whisper báo theo từng cửa sổ ~30s audio (video ngắn hơn chỉ có 0% và 100%); lúc tải model và dò ngôn ngữ chưa có %.

**CẬP NHẬT 2026-12-05 (phiên N2, commit `463a2b9`). Không có code dở. Khối này là việc hiện hành.**
1. N2 xong ở Linux (352 test, cùng 5 lỗi môi trường cũ; đã xem khung xuất 1280x720 với font DejaVu). CHƯA chạy Windows (font Segoe UI/Arial).
2. Chủ repo: `git pull` -> tick 'Bôi đen mép trên' -> 'Xem vùng che' -> Xử lý video ngắn. Test: `venv\Scripts\python.exe -m unittest tests.test_top_box_text tests.test_top_box`.
3. Hạn chế: ô càng nhỏ chữ càng nhỏ, quá nhỏ thì chỉ còn ô đen (có log cảnh báo); đổi chữ lúc đang dừng duyệt bản dịch không có tác dụng.

**CẬP NHẬT 2026-12-05 (chủ repo báo test ok sau phần N). Không có code dở. Khối này là việc hiện hành.**
1. N DONE (chủ repo báo ok, không kèm log; không rõ các mục J/I/E1/K và 5 mục end-to-end đã được thử chưa -> giữ nguyên chưa tick).
2. Việc code kế tiếp nếu được yêu cầu: D7 (nhánh mới tách từ `main`, trình plan trước).
3. Nhánh feature chưa gộp phần gỡ ProPainter và N vào `main`; chỉ gộp khi chủ repo yêu cầu.

**CẬP NHẬT 2026-12-05 (phiên phần N, commit `a066173`). Không có code dở. Khối này là việc hiện hành; khối gỡ ProPainter bên dưới vẫn còn hiệu lực.**
1. N xong ở Linux, CHƯA chạy Windows. 344 test, cùng 5 lỗi môi trường cũ; `python main.py` offscreen không traceback.
2. Chủ repo: `git pull`, tab 'Biên tập video' -> tick 'Bôi đen mép trên (che logo)' -> 'Xem vùng che' -> chỉnh 3 ô cho khít logo -> Xử lý video ngắn -> xem video xuất. Chạy test: `venv\Scripts\python.exe -m unittest tests.test_top_box tests.test_cover_band`.
3. Hạn chế: (a) đổi ô đen trong lúc đang dừng để duyệt bản dịch KHÔNG có tác dụng (`_continue_after_review` dùng `_pending_options` chụp lúc bấm Xử lý; dải mờ cũng vậy) — nếu cần thì sửa ở hàm đó; (b) video đã xuất xong muốn đổi phải xử lý lại; (c) ô đen đứng yên một chỗ; (d) cột phải tab Biên tập tràn ngang 7px ở 1440x900, đo trước và sau N như nhau.

**CẬP NHẬT 2026-12-05 (phiên gỡ ProPainter, commit `a0db51e`). Không có code dở. Khối này là việc hiện hành; MỌI mục về ProPainter/M0–M5 ở các khối dưới đã HUỶ.**
1. Đã gỡ: `modules/video_processing/propainter_runner.py`, `utils/inpaint_regions.py`, `utils/logo_removal.py`, `scripts/install_propainter.ps1`, 10 file test; `workflow.py`, `qt_app.py`, `preview_helpers.py`, `config.py` trở về đúng trạng thái trước M (`a7cab21`). Làm mờ / thanh đen / giữ sub giữ nguyên. `.gitignore` vẫn bỏ qua `tools/`.
2. Test mới `tests/test_legacy_cover_mode.py` (2): config cũ `cover_mode=propainter` -> làm mờ.
3. Linux: trước khi gỡ 403 test, sau khi gỡ 334 test; cùng 5 lỗi trùng tên (`test_all_tabs_ui::test_tab3...`, `test_timeline_media` x3, `test_qt_app::test_open_output...`). `python main.py` offscreen chạy 15s không traceback. CHƯA chạy Windows.
4. Chủ repo: `git pull` trên nhánh `feature/ai-translate-timeline-rework`, mở app, kiểm tab 'Biên tập video' không còn mục logo/ProPainter, 'Xem vùng che' và Xử lý video ngắn với chế độ làm mờ. Thư mục `tools\ProPainter` (nếu đã cài) không còn được dùng, có thể tự xoá.
5. Việc còn mở (không đổi): bấm tay dải che với video thật (J); Gemini thật (I); 'Test end-to-end cuối cùng'; D7; phần còn lại của K5. Phần A: các mục code đã tick, chỉ còn chạy AI thật (đã BỎ QUA) — KHÔNG code lại.

**CẬP NHẬT 2026-12-05 (phiên sửa M3c/M3d). Không có code dở. Sau M3c lỗi tiếp theo là đường dẫn tiếng Trung (M3d, đã sửa, chờ Windows).** Chủ repo chạy bước 4 chế độ 'Xoá sub gốc bằng ProPainter': lỗi đường dẫn tương đối (xem M3c), app tự rơi về làm mờ đúng thiết kế. Việc tiếp: chủ repo cập nhật code (`git pull` hoặc `git am`), chạy lại video NGẮN (5–10s) — video 7243 khung ở chế độ xoá sub sẽ rất lâu; gửi log `ProPainter: ...`, VRAM đỉnh, thời gian, kết quả; nếu còn lỗi thì gửi nguyên traceback.

**CẬP NHẬT 2026-12-05 (phiên ProPainter M1–M4, nhánh `feature/ai-translate-timeline-rework`, nền `bd25834`, commit PROGRESS ngay sau đó). Không có code dở. Khối này là việc hiện hành; các khối dưới vẫn còn hiệu lực ở điểm không trùng.**
0. Phát hiện đầu phiên: `git log` đã có M2/M3/M3b (cc25d56, 0186f44, de4a663) nhưng PROGRESS.md vẫn ghi "chỉ có plan" → đã đồng bộ lại ở mục M. Làm tiếp từ M1/M4, KHÔNG code lại M2/M3.
1. Chủ repo cài: `git pull` (hoặc `git am`, xem dưới) rồi `powershell -ExecutionPolicy Bypass -File scripts\install_propainter.ps1`. Cuối script phải in `dung duoc GPU: True`, tên GPU và arch có `sm_120`. Script lỗi ở bước nào thì gửi nguyên log: đây là phần CHƯA chạy thử lần nào.
2. Chạy test trên Windows: `venv\Scripts\python.exe -m unittest tests.test_logo_removal tests.test_step4_inpaint tests.test_preview_logo_box tests.test_logo_removal_ui tests.test_inpaint_regions tests.test_propainter_runner`.
3. Bấm tay (M5): tab 'Biên tập video' → tick 'Xoá logo bằng ProPainter' → 'Xem vùng che' thấy khung đỏ → chỉnh 4 ô cho khít logo → Xử lý một video NGẮN (5–10s) trước. Ghi lại: (a) log `->  ProPainter: N vùng, M ô, K khung`; (b) VRAM đỉnh (Task Manager → GPU, hoặc `nvidia-smi -l 1`); (c) thời gian xử lý; (d) logo có sạch không, có vệt/nhấp nháy không; (e) so với FFmpeg `delogo` nếu muốn. Sau đó thử chế độ 'Xoá sub gốc bằng ProPainter (rất chậm)'.
4. Nếu hết VRAM: trong `src/utils/inpaint_regions.py` hạ `DEFAULT_MAX_TILE_PIXELS` (hiện 512*256) hoặc trong `propainter_runner.py` hạ `subvideo_length` (hiện 50) / `DEFAULT_CHUNK_FRAMES` (hiện 240). CHƯA CÓ số đo VRAM thật nào — các giá trị này là ước lượng từ README ProPainter (640x480 fp16 ≈ 6–7 GB).
5. Hạn chế đã biết, chưa xử lý: (a) logo phải đứng yên một chỗ suốt video (một hộp cố định; Bilibili đôi khi đổi vị trí); (b) chế độ ProPainter cho dải sub xử lý cả dải ngang full suốt video → nhiều ô × nhiều khung, rất chậm; (c) 'Xem vùng che' chỉ vẽ VIỀN, không chạy ProPainter; (d) mỗi đoạn 240 khung chạy độc lập nên vật chuyển động qua vùng có thể khác nhẹ ở ranh giới đoạn; (e) giả định video CFR; (f) khi ProPainter lỗi thì chỉ có dòng cảnh báo trong log — video vẫn ra nhưng còn logo; (g) `propainter_dir` chưa có ô trên giao diện; (h) video_goc luôn là bản gốc còn logo nên 'Khung thật' ở tab Chỉnh lồng tiếng và 'Xem vùng che' vẫn thấy logo.
6. Môi trường test Linux: như các khối dưới + `pip install --break-system-packages PySide6==6.8.3 psutil requests pyflakes` (Python hệ thống chặn pip thường theo PEP 668). Mốc mới: **395 test, 5 lỗi môi trường cũ**.
7. Giao patch: connector GitHub chỉ-đọc (ghi trả 403 từ các phiên trước) và sandbox không có credential git → đóng gói `git format-patch` (7 patch từ `de4a663`, file `0001-…` đến `0007-…`); `git am --keep-non-patch` để giữ tiền tố `[M…]`.

**CẬP NHẬT 2026-12-05 (thêm phần M vào plan, chưa code). Khối ngay bên dưới (dải che chỉnh tay) vẫn còn hiệu lực.** Việc kế tiếp theo thứ tự: (1) chủ repo bấm tay dải che với video thật; (2) M0 thử ProPainter ngoài app trên máy chủ repo (cần GPU, sandbox không làm được).

**CẬP NHẬT 2026-12-05 (phiên dải che chỉnh tay). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
1. Quyết định của chủ repo (thay mọi plan J1–J6 cũ): dải che NGANG FULL, đặt vừa khít sub gốc, che SUỐT CẢ VIDEO. Chỉ chỉnh vị trí lên/xuống và độ cao. Không dò tự động, không canh theo thời gian sub.
2. DONE (test Windows 41/41 OK, 2026-12-05): `[J1]` `utils/cover_band.py`, `workflow.step4_cover`, `video_encoder.render_clean_video`, 2 ô 'Dải mờ cách đáy' / 'Độ cao dải mờ' (%), config `cover_band_bottom_pct` / `cover_band_height_pct` (mặc định 5 / 14); `[J2]` giữ `video_goc.*` trong thư mục output, 'Xem vùng che' dựng trên video gốc. Test `tests/test_cover_band.py`, `tests/test_preview_original.py`.
3. Chủ repo đã chạy trên Windows (2026-12-05): `test_cover_band`, `test_preview_original`, `test_edit_video_tab`, `test_settings_persist`, `test_qt_app`, `test_review_before_dub` = 41 test OK. CÒN CHỜ bấm tay với video thật: xử lý -> 'Xem vùng che' -> chỉnh 2 ô cho khít -> Xử lý lại -> xem video xuất.
4. Hạn chế: sau một lần chạy xong, đổi dải phải bấm Xử lý và chạy lại TỪ ĐẦU. Đề xuất (chưa được duyệt, chưa code): nút 'Che lại' chỉ chạy lại bước 4–6 từ `video_goc`.
5. Chưa đổi: vị trí sub Việt vẫn tính theo công thức cũ từ mép dưới dải (đơn vị libass), có thể không nằm giữa dải; chỉnh bằng 'Lệch vị trí phụ đề'. `subtitle_detector.py` và test J0 còn nguyên nhưng pipeline không dùng nữa.
6. Test Linux phiên này: 223 test, 23 lỗi trùng mốc trước khi sửa (thiếu PySide6, ffmpeg 6.1).

**CẬP NHẬT 2026-12-05 (phiên J0, nền `eed0083`). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
0. (cập nhật sau) Windows ĐÃ chạy 18/18 test OK và số đo mốc đã ghi ở 'Số đo MỐC J0 trên Windows' (mục J) — việc 'chạy trên Windows và gửi bảng' ở mục 1 bên dưới ĐÃ XONG, không cần làm lại. Ghi chú: `git am` các patch J0 áp dụng lệch thứ tự (J0d trước J0b/J0c) — nội dung đúng, không cần sửa.
1. J0 xong ở Linux, giao bằng 3 patch `git am --keep-non-patch` (connector GitHub chỉ có quyền đọc, ghi trả 403 nên không push được; J0a chủ repo đã áp dụng và 11/11 test pass trên Windows). Chủ repo chạy `venv\Scripts\python.exe -m unittest tests.test_sub_detection_fixtures tests.test_sub_detection tests.test_sub_detection_scoring -v` và gửi bảng '[J0c] So do MOC' in ra trên Windows để so với số Linux (font Arial thật có thể cho số khác).
2. Việc code kế tiếp: **J1** (che theo khoảng thời gian detect thật + quy đổi ngược offset/scale/speed). Chưa viết gì. Đọc trước: `workflow.py::step4_cover`, `_retime_cover_events`, `_apply_subtitle_timing`; `video_encoder.py::render_clean_video`, `_build_enable_expr`. Trình plan trước khi code, viết test ffmpeg thật TRƯỚC (speed 1.0 và 1.25: frame trong khoảng sub phải bị mờ, ngoài khoảng giữ nguyên) rồi mutation check. Fixture J0b dùng lại được để dựng video thử.
3. Phát hiện ở J0: detector không thấy sub nằm ở nửa trên khung (J-e) — để J3.
4. Nhắc: `git am` mặc định xoá tiền tố `[J0x]` khỏi tiêu đề; phải dùng `--keep-non-patch`.

**CẬP NHẬT 2026-12-05 13:18 (chủ repo báo test OK trên Windows sau `5c8095e`). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
1. L1, L2, L3 DONE (chủ repo báo "test ok"; không kèm log).
2. Việc code kế tiếp: **J0** (mục J): video giả bằng ffmpeg + hàm `score_detection`, ghi số đo mốc của detector hiện tại vào mục J, CHƯA sửa detector. Chưa viết gì cho J0. Nên xin chủ repo 1–2 video đang bị làm mờ sai (giây nào, chỗ nào).
3. Còn tồn, chưa làm: K5 phần font/màu (K-d, cần chủ repo quyết); cột phải tab 'Biên tập video' tràn ngang 27px ở cửa sổ 1440; mục 'Test end-to-end cuối cùng' vẫn chưa được xác nhận từng mục.

**CẬP NHẬT 2026-12-05 (phiên L3, commit `798923b`). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
1. Windows sau `9c9fbcd`: 25/26, fail `test_playback_emits_video_frame_on_load_and_seek_without_play`. Tái hiện trên Linux (đặt video 1080p vào `output/`): 10 lần `_load_preview` (2.64s) từ `singleShot(200)` của các cửa sổ test trước dồn vào test này, quá hạn chờ 2s. Sửa: bỏ singleShot, chỉ dựng khi cửa sổ xem vùng che mở (`_refresh_open_preview`). Sau sửa: 0 lần, 27/27 OK; cả bộ 300 test, 1 lỗi môi trường. CHỜ chạy lại Windows.
2. Còn chờ bấm tay trên Windows 4 bước của L1/L2. Sau đó J0.

**CẬP NHẬT 2026-12-05 (phiên L2, commit `a1db1fc`). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
1. Chủ repo chọn: một màn hình, tên 'Biên tập video', thêm nút 'Mở thư mục output'. L2 xong ở Linux: bỏ `_preview_page`, thêm `StudioWindow._preview_section/_build_preview_dialog/_open_preview_dialog`, `TimelineEditor.add_inspector_section`; thứ tự trang = `PAGE_STUDIO, PAGE_EDITOR, PAGE_VOICE, PAGE_LOG`. Test `tests/test_edit_video_tab.py`. Cả bộ: 299 test, 1 lỗi môi trường (`test_open_output...`, FFmpeg 7). Đã chụp màn hình offscreen 1920x1040; CHƯA chạy Windows (L1 và L2).
2. 'Khung thật' KHÔNG ghép vùng che (timeline xuất từ `project.video`, thiết lập che chỉ áp dụng khi Xử lý video); vùng che xem bằng nút 'Xem vùng che'.
3. Chủ repo cần thử trên Windows: chỉnh thiết lập -> tắt app -> mở lại; nút 'Xem vùng che' (video có và không lồng tiếng), Lưu SRT; nút Mở thư mục output.
4. Còn tồn: cột phải tràn ngang 27px ở cửa sổ 1440 (có từ trước). Việc kế tiếp sau khi chủ repo xác nhận: J0.

**CẬP NHẬT 2026-12-05 (phiên L, yêu cầu mới của chủ repo). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
1. Chủ repo xác nhận K5 + sửa lỗi con trỏ bấm tay trên Windows: đúng.
2. L1 xong ở Linux (commit `3fda3f7`, 295 test, 1 lỗi môi trường `test_open_output...`; CHƯA chạy Windows): `StudioWindow._bind_settings_autosave/_save_settings/closeEvent`; `tests/__init__.py` chuyển CONFIG_FILE sang thư mục tạm; test `tests/test_settings_persist.py`.
3. L2 CHƯA code: gộp tab 'Xem trước' (`qt_app.py::_preview_page`) vào tab 'Chỉnh lồng tiếng' (`views/timeline_editor.py`) và đổi tên tab. ĐANG CHỜ chủ repo chọn bố cục. Lưu ý: tab Xem trước còn dùng được khi video KHÔNG lồng tiếng (không có `dub_timeline.json`), không được làm mất chức năng này.
4. J0 hoãn sau L2.

**CẬP NHẬT 2026-12-05 (phiên K5 khung từ file xuất, commit `b06e079`). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
1. Đã xong (Linux): khung soi lại lấy từ chính file đã xuất. Với FFmpeg 7.0.2: 291 test, 1 lỗi môi trường (`test_qt_app::test_open_output...`, `os.startfile`). Với FFmpeg 6.1.1: thêm 4 lỗi cũ do `-/filter_complex`. Đã chạy một lần xuất thật qua `TimelineEditor.export()`, hộp thoại hiện đúng chữ. Windows (2026-12-05, chủ repo, sau pull `7516ea7`): 3 module `test_timeline_exported_frame`, `test_timeline_real_frame`, `test_timeline_burn_flag` 20/20 OK; bấm tay trong app: CHƯA có kết quả.
2. Chủ repo chạy: `venv\Scripts\python.exe -m unittest tests.test_timeline_exported_frame tests.test_timeline_real_frame tests.test_timeline_burn_flag`, rồi bấm tay: tab Chỉnh lồng tiếng, tick ghi phụ đề -> Xuất -> hộp thoại 'Khung từ file đã xuất' phải hiện; bỏ tick -> không hiện.
3. Việc code kế tiếp: **J0** (mục J): script tạo video giả bằng ffmpeg + hàm `score_detection`, ghi số đo mốc của detector hiện tại vào mục J, CHƯA sửa detector. CHƯA viết gì cho J0.
4. K5 chưa tick vì font/màu (K-d) chưa làm: `burn_subtitle` chưa nhận font/màu; cần chủ repo quyết có muốn đổi video xuất không.

**CẬP NHẬT 2026-12-05 (lỗi chủ repo báo: không gõ/xóa được trong ô phụ đề).** Nguyên nhân: mỗi phím -> `_populate_inspector` gọi `setPlainText` -> con trỏ về đầu (cả `sub_text_edit` và `text_edit`). Sửa: `timeline_editor._set_text_if_changed`. Test `tests/test_timeline_text_cursor.py` (tái hiện trước khi sửa). Linux 281 test, 5 lỗi môi trường cũ; CHỜ chủ repo thử trên Windows (cả gõ bằng Unikey). Ghi nhận chưa sửa: mỗi phím là 1 bước Hoàn tác.

**CẬP NHẬT 2026-12-05 (phiên K4). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
1. Đã xong (Linux, 278 test, 5 lỗi môi trường cũ; CHƯA chạy Windows): `_run_ff` đóng pipe stderr; overlay tab Chỉnh ngắt dòng ở 45 ký tự như SRT khi xuất (`srt_generator.wrap_srt_text`); K4 nút 'Khung thật'.
2. Chủ repo chạy: `venv\Scripts\python.exe -m unittest tests.test_run_ff_closes_pipe tests.test_subtitle_burn_golden tests.test_timeline_real_frame`, rồi bấm tay: dừng ở một câu dài -> bấm 'Khung thật' -> so với overlay và file đã xuất.
3. Giới hạn còn lại: (a) khổ hẹp/video dọc, dòng vẫn quá rộng sau 45 ký tự thì libass tự ngắt và chia đều dòng, Qt nhồi đầy từng dòng (test dọc: bề rộng 907 vs 830px); (b) cột inspector tràn ngang 27px ở 1440x900 (20px có từ trước, thêm ~7px từ khi nút Đặt lại hiện dấu &).
4. Việc kế tiếp: phần còn lại của K5 (sau `_on_export_done`, hiện khung lấy từ CHÍNH FILE `burned_video`), rồi J0.

**CẬP NHẬT 2026-12-05 (Windows, sau khi pull cb65dd9).** Chủ repo chạy 4 module test K: 22 test, chỉ `test_export_matches_shared_geometry` fail (9 subtest, chiều cao chữ 50/33/89px so với 46/31/82px); các test khác pass, gồm overlay khớp video xuất. Nguyên nhân: test ghi cứng số đo nét chữ của Liberation Sans. Đã sửa test (đọc số đo từ font trên máy), Linux pass; ĐÃ chạy lại trên Windows (2026-12-05, sau `8aa99cc`): 4/4 OK -> phần TEST của K2, K6, K-e, K5 (ô ghi sub) đã pass Windows. Còn thấy `ResourceWarning: unclosed file` khi `burn_subtitle` gọi `_run_ff` (chưa sửa, chưa đọc `_run_ff`). Bấm tay trong app: chưa có kết quả.

**CẬP NHẬT 2026-12-05 (phiên K-e + K5, nền 4691e14). Không có code dở. Mục này thay các khối bên dưới ở điểm trùng.**
1. Đã xong: K-e, K5 phần ô ghi sub, sửa chữ nút Đặt lại; tick bù K2/K6. Linux: 269 test, 5 lỗi môi trường cũ (`test_all_tabs_ui::test_tab3...`, `test_timeline_media` x3, `test_qt_app::test_open_output...`).
2. Chủ repo chạy trên Windows: `venv\Scripts\python.exe -m unittest tests.test_timeline_burn_flag tests.test_subtitle_geometry tests.test_timeline_overlay_libass_units tests.test_subtitle_burn_golden` rồi bấm tay: (a) tick ô ghi sub ở tab Chỉnh -> tab Xử lý đổi theo và ngược lại; (b) Xuất, file video có/không có chữ đúng theo ô; (c) so cỡ + vị trí sub giữa overlay và file xuất (Arial thật, Linux không đo được).
3. Việc code kế tiếp: **K4** — nút/khung "Khung thật (FFmpeg)" trong `src/views/timeline_editor.py`, tái dùng `src/helpers/preview_helpers.py::render_local_preview_composite` với `_sub_font_scale/_sub_font_size/_sub_margin_px` và `_render_meta`; render ở thread nền, debounce khi đổi vị trí. Viết test trước. CHƯA đọc kỹ chữ ký hàm này.
4. Sau K4: phần còn lại của K5 (khung lấy từ file đã xuất, sau `_on_export_done`), rồi J0.
5. Ghi nhận, chưa sửa: cột inspector tab Chỉnh vẫn tràn ngang 20px ở cửa sổ 1440x900 (viewport 237, nội dung 257; có từ trước).

**CẬP NHẬT 2026-12-05 (phiên K3, nền = K1c). Không có code dở. Mục này thay mục 'phiên K1' ngay bên dưới ở các điểm trùng.**
1. K3 xong ở Linux, đóng gói patch `git am` (sandbox không push được). Chủ repo: `git am <patch K3>` rồi `venv\Scripts\python.exe -m unittest tests.test_timeline_subtitle_style_controls tests.test_timeline_overlay_source_size tests.test_timeline_editor_ui tests.test_qt_app tests.test_all_tabs_ui` (lưu ý `test_qt_app` + `test_all_tabs_ui` có sẵn lỗi môi trường Linux; trên Windows kỳ vọng sạch hoặc chỉ các lỗi cũ).
2. Chủ repo bấm tay trên Windows: (a) tab Chỉnh lồng tiếng → mục 'Phụ đề (S1)' có 'Nâng sub lên' + 'Cỡ chữ' + nút Đặt lại; kéo giá trị → sub trên video đổi vị trí/cỡ ngay; (b) đổi ở tab Chỉnh rồi sang tab Xem trước: ô 'Lệch vị trí phụ đề' / 'Cỡ chữ' đổi theo, và ngược lại; (c) xuất video từ tab Chỉnh (bật 'Ghi phụ đề Việt vào video xuất') và so vị trí sub trong file xuất — NHỚ: tới khi K2 xong, overlay còn nhỏ hơn video xuất vì lệch đơn vị `h/288`, nên chỉ so được HƯỚNG (lên/xuống) và việc có đổi hay không, chưa so được độ lớn.
3. Việc code kế tiếp: **K2 + K6** — làm trước hết hàm hình học thuần dùng chung (gợi ý trong `src/modules/video_processing/subtitle_burner.py`, cạnh `compute_subtitle_layout`) trả `font_size_ass`, `margin_v_ass`, `ass_scale = video_h/288` và pixel thật để vẽ; `burn_subtitle`, `render_local_preview_composite` và `TimelineEditor._layout_sub_overlay` (đang tự nhân `scale_y = h/src_h` rồi coi cỡ chữ như pixel) cùng gọi hàm đó. K0 mặc định Phương án 1 (giữ đơn vị hiện tại → video xuất KHÔNG đổi, config cũ vẫn đúng). Test golden bằng ffmpeg thật: `burn_subtitle` ở 1920x1080, 1280x720, 1080x1920 × 3 margin → đo đáy chữ + tỉ lệ cỡ chữ so với hàm thuần (sai số ±2px; Linux không có Arial nên so vị trí đáy và tỉ lệ, không so pixel tuyệt đối), kèm mutation đổi hệ số `h/288`. Đo đã có sẵn ở bảng 'ĐÃ ĐO' mục K (FontSize=32, MarginV=50 @1080p → chữ cao 76px, cách đáy 209px). Trước K2 hỏi chủ repo (không chặn): có đang tự chỉnh 'Cỡ chữ' khác 0 để bù chữ nhỏ không (đổi hệ số sẽ làm overlay to lên đáng kể).
4. Sau K2/K6: K-e (đọc `src/config.py::save_app_config` xem cờ `burn_sub` có bị cũ không, 5 phút, làm trước K5), K4, K5. Phần J (làm mờ) chưa động tới; J0 vẫn là bước đầu của J.
5. Môi trường test Linux như các khối bên dưới; mốc mới **247 test, 5 lỗi môi trường cũ**.

**CẬP NHẬT 2026-12-05 (phiên K1, nhánh `feature/ai-translate-timeline-rework`, nền e019d11). Không có code dở. Mục này thay mục 'phiên K8f' ngay bên dưới ở các điểm trùng.**
1. K1 ĐÃ XONG ở Linux, đóng gói bằng patch `git am` vì sandbox không push được (không có credential git). Chủ repo: `git checkout feature/ai-translate-timeline-rework` + `git pull`, `git am 0001-*.patch 0002-*.patch 0003-*.patch` (đúng thứ tự tên), rồi `venv\Scripts\python.exe -m unittest tests.test_source_video_size tests.test_timeline_overlay_source_size tests.test_subtitle_overlay_fit tests.test_timeline_editor_ui`. Nếu `git am` báo xung đột ở PROGRESS.md (vì bạn sửa file này sau e019d11): `git am --abort`, rồi `git am --exclude=PROGRESS.md` cho cả 3 patch.
2. Chủ repo xác nhận trên Windows (Arial thật; chưa đo được ở Linux): (a) mở tab Chỉnh lồng tiếng với video đã xử lý có `subtitle_bottom_y` → vị trí sub Việt trên overlay phải gần với tab Xem trước hơn trước (lề dưới đúng theo video gốc, không bị lệch do khung proxy); (b) K8f (từ phiên trước): câu ngắn 1 dòng, không bị cắt viền. Còn lệch đơn vị `h/288` giữa overlay và video xuất (chữ trong tab vẫn nhỏ hơn video xuất nhiều lần) — CHƯA chữa, là K2; đừng so kích thước chữ tuyệt đối giữa hai nơi trước khi K2 xong.
3. Việc code kế tiếp (plan trước, mỗi bước 1 commit): **K3 rút gọn** — thêm vào tab Chỉnh lồng tiếng 2 ô 'Vị trí lên/xuống' (`subtitle_margin_px`, bước 4, khoảng -240..240 như `preview_margin` ở `qt_app.py` dòng ~644) và 'Cỡ chữ' (`subtitle_font_size`, 0..96, 0 = tự động, như `preview_font_size` dòng ~615) + nút Đặt lại. Điểm nối: `TimelineEditor.set_subtitle_style` (`timeline_editor.py` ~dòng 1485, đã nhận `font_scale/font_size/margin_px`) và `StudioWindow._sync_timeline_subtitle_style` (`qt_app.py` dòng 284, nối từ `valueChanged` của 3 ô ở dòng 276). Cần đồng bộ HAI CHIỀU (đổi ở tab Chỉnh → cập nhật `preview_margin/preview_font_size` của tab Xem trước, có chặn vòng lặp tín hiệu bằng `blockSignals` hoặc cờ guard như `_inspector_guard`). `ExportWorker` (`timeline_editor.py` ~dòng 405-432) và `_export` (~dòng 1135) đã nhận sẵn hai giá trị nên xuất dùng đúng giá trị đang chỉnh. Test: Qt offscreen — đổi ô ở tab Chỉnh → ô tab Xem trước đổi theo và ngược lại; overlay đổi vị trí; `ExportWorker` nhận đúng giá trị. KHÔNG làm chỉnh ngang/kéo-thả (quyết định chủ repo).
4. Sau K3: **K2 + K6** (overlay theo đơn vị libass `h/288` bằng một hàm hình học dùng chung với `subtitle_burner.compute_subtitle_layout`; test golden ffmpeg 3 độ phân giải × 3 margin, kèm mutation đổi hệ số `h/288`). K0 mặc định Phương án 1 (giữ đơn vị cũ, video xuất không đổi) nếu chủ repo không có ý kiến khác. Rồi K4/K5, K-e (đọc `src/config.py::save_app_config` xem cờ `burn_sub` có bị cũ không — việc 5 phút, nên làm trước K5).
5. Phần J (làm mờ) chưa động tới; J0 vẫn là bước đầu của J. Môi trường test Linux: như mục 5 của khối 'phiên K8f' bên dưới; mốc mới **236 test, 5 lỗi môi trường cũ** (tên lỗi không đổi). Clone được repo công khai bằng `git clone` trong sandbox nhưng KHÔNG push được; đọc/ghi qua GitHub connector hoặc patch.

**CẬP NHẬT 2026-12-05 (phiên K8f, nhánh `feature/ai-translate-timeline-rework`, nền 2b5a1ee). Không có code dở. Mục này thay mục 'CẬP NHẬT (phiên lập plan J/K)' ngay bên dưới ở các điểm trùng; J/K còn lại giữ nguyên.**
1. K8f ĐÃ XONG ở Linux và được đóng gói bằng patch (`git am`), vì sandbox không push được lên GitHub. Chủ repo: `git checkout feature/ai-translate-timeline-rework` + `git pull`, `git am <các file .patch theo thứ tự tên>`, rồi chạy `venv\Scripts\python.exe -m unittest tests.test_subtitle_overlay_width tests.test_subtitle_overlay_fit tests.test_timeline_editor_ui`.
2. Chủ repo xác nhận bằng mắt trên Windows (font Arial thật, chưa đo được ở Linux): mở tab Chỉnh lồng tiếng với video có sub → câu ngắn phải 1 dòng, câu dài tối đa ~2 dòng, chữ không bị cắt viền ở mép. Nếu vẫn xuống dòng sớm → báo kèm câu + độ phân giải; khi đó mở lại g5/K-b (có thể do cỡ chữ lệch đơn vị /288, chưa chữa).
3. Việc code kế tiếp (theo thứ tự, mỗi bước 1 commit, plan trước): **K1** — `timeline_editor.py::_layout_sub_overlay` và `load_path` (dòng ~969-979 cũ) đọc khóa `video_width`/`video_height` (vẫn chấp nhận `video_w`/`video_h`), lấy kích thước video GỐC bằng `get_dims` thay vì khung proxy 480p; tách phần hình học thành hàm thuần + test. Rồi **K3 rút gọn** (ô 'Vị trí lên/xuống' + 'Cỡ chữ' + nút Đặt lại, đồng bộ hai chiều với `preview_margin`/`subtitle_margin_px` và `subtitle_font_size`; `ExportWorker`/`export_timeline_project` đã nhận sẵn hai giá trị này). Rồi **K2 + K6** (overlay theo đơn vị libass `h/288`, test golden ffmpeg). K0 mặc định Phương án 1 (giữ đơn vị cũ, video xuất không đổi) nếu chủ repo không có ý kiến khác.
4. Phần J (làm mờ) chưa động tới; J0 vẫn là bước đầu của J.
5. Môi trường test Linux đã chạy được cả test Qt: `pip install PySide6==6.8.3 numpy pillow requests psutil pyflakes`; stub `torch, torchaudio, whisper, cv2, yt_dlp, winsound, tkinter` bằng `sitecustomize.py` đặt ngoài repo (`PYTHONPATH=<thư mục đó>:.`), `QT_QPA_PLATFORM=offscreen`. Mốc mới: 219 test, 5 lỗi môi trường cũ (`test_timeline_media` x3, `test_all_tabs_ui::test_tab3...`, `test_qt_app::test_open_output...`).

**CẬP NHẬT 2026-12-05 (phiên lập plan J/K, nhánh `feature/ai-translate-timeline-rework`, HEAD trước commit này là cc3cf88). CHƯA có dòng code nào của J/K. Mục này là việc hiện hành; khối "phiên làm phần I" ngay bên dưới vẫn còn hiệu lực cho các mục chưa xong nhưng đứng SAU J/K.**
1. Đầu phiên: `git checkout feature/ai-translate-timeline-rework` + `git pull`, đọc lại mục J và K ở trên.
2. Cần chủ repo xác nhận (không chặn việc bắt đầu, nhưng nên trả lời sớm): (a) K0: chọn Phương án 1 hay 2 về đơn vị vị trí/cỡ sub (mặc định Phương án 1 nếu không có ý kiến); (b) chủ repo có đang tự chỉnh "Cỡ chữ" khác 0 không (ảnh hưởng K7); (c) gửi 1–2 video mà làm mờ đang sai (kèm mô tả: mờ lệch lúc nào/chỗ nào) để chạy thử J6 — nếu chưa có thì J0–J4 vẫn làm bằng video giả.
3. Việc code đầu tiên: J0 (video giả + `score_detection` + ghi số đo mốc của detector hiện tại vào mục J, chưa sửa detector). Rồi J1 (tác động lớn nhất: đang che theo thời gian câu dịch và lệch trục thời gian khi speed/offset/scale khác mặc định) → J2 → J3 → J4.
4. K độc lập với J ở phần code nên có thể xen kẽ: K1 + K2 rẻ nhất và sửa ngay khác biệt lớn nhất (K-b + đơn vị /288); K3–K5 làm sau khi K0 được chốt; K6 làm cùng K2 để khóa hợp đồng bằng test.
5. Trước khi kết thúc mỗi phiên: tick đúng checkbox, ghi số đo/kết quả test thật vào mục J hoặc K, viết lại khối này.
6. Kiểm chứng K-e (cờ `burn_sub` có cũ không) bằng cách đọc `src/config.py::save_app_config` — việc 5 phút, nên làm trước K5.
7. Môi trường sandbox Linux có ffmpeg 6.1.1 + libass (`subtitles`, `drawtext`) + numpy + PIL nên dựng video giả và đo pixel được; KHÔNG có font Arial.
8. `prompt_thuc_thi.md` CHƯA có mục J/K; nếu muốn đồng bộ thì thêm ở phiên sau (J/K hiện chỉ nằm trong file này).
9. K-g/K8 (2026-12-05): hiện mới là giả thuyết đọc từ `subtitle_burner.py` (g1–g4), chưa tái hiện, chưa đo. Việc đầu tiên: K8a (chỉ đọc) rồi K8b (đo) — KHÔNG sửa `force_style` trước khi có số đo. K8a/K8b không phụ thuộc K0 (làm được ngay, nên làm trước K2); K8c đứng sau K0 + K2.
10. Cần chủ repo trả lời cho K-g: sub xuống dòng sớm thấy ở ĐÂU (video xuất / tab Xem trước / tab Chỉnh lồng tiếng), video ngang hay dọc, 1–2 câu cụ thể bị ngắt (chép nguyên câu + chỗ ngắt), và có đang tự chỉnh "Cỡ chữ" khác 0 không (ảnh hưởng K8c). Chưa có thì K8a–K8b vẫn làm bằng câu giả.
11. Cập nhật 2026-12-05 (sau câu trả lời của chủ repo): video xuất KHÔNG ngắt sớm, chỉ tab Chỉnh lồng tiếng → ưu tiên g5 (xem K-g): chạy script đo trên Windows để xác nhận, rồi làm K8f; K3 rút gọn còn Vị trí lên/xuống + Cỡ chữ (xem 'Quyết định của chủ repo' dưới K8e). K8a/K8b (đọc SRT, đo libass) hạ ưu tiên vì video xuất không lỗi.

**(Phiên làm phần I — các mục 1–5 dưới đây còn hiệu lực nhưng xếp SAU việc J/K ở trên; phần "Ghi chép cũ" bên dưới là lịch sử.)** CẬP NHẬT 2026-12-05, nhánh `feature/ai-translate-timeline-rework`.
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
📝 Lỗi 'dòng trống' ở bảng review là hậu quả của dữ liệu đầu vào (đoạn Whisper tức thời bị xoá chữ rồi bị ép dài 0.05s), không phải của bảng: sửa ở nguồn + lọc khi đọc checkpoint cũ để người dùng không phải chạy lại bước 2 dài 2 giờ, thay vì nới lỏng validator. Khi sandbox không có mạng để clone repo, trích NGUYÊN VĂN các hàm cần test (kèm test tích hợp) rồi chạy trước/sau khi sửa, và ghi rõ đó là bản trích. Mutation bằng cách ghi đè file nhiều lần trong cùng một giây cần `python -B`: bytecode cũ (cùng mtime-giây, cùng kích thước) từng làm dòng 'restored' báo fail sai.
📝 Móc vào thanh tiến độ nội bộ của thư viện thì phải test bằng chính thư viện thật (không cần trọng số: dựng model tí hon), vì stub không phát hiện được khi thư viện đổi cách gọi.
📝 Thêm bộ lọc hình mới vào bước render phải xét cả nhánh passthrough (không che, tốc độ 1.0) và ánh xạ audio; test ma trận mọi chế độ che x tốc độ.
📝 Gỡ một tính năng nằm trong dải commit liền nhau: xác nhận dải chỉ chứa tính năng đó rồi khôi phục file về mốc trước nó, ít sót hơn xoá tay. Giá trị config cũ trỏ tới tính năng đã gỡ phải có test đường lùi.
📝 Công cụ dùng OpenCV trên Windows không đọc được đường dẫn không-ASCII; tên video/thư mục output của app thường là tiếng Trung/Việt nên mọi tiến trình ngoài đọc ảnh bằng cv2 phải chạy trên thư mục tạm ASCII. Test phải dùng tên thư mục tiếng Trung thật. Mỗi lần sửa một lỗi môi trường thật chỉ lộ lỗi kế tiếp: đừng báo xong trước khi chạy thật trên máy chủ repo.
📝 Tiến trình con chạy với `cwd` khác gốc dự án thì mọi đường dẫn truyền vào phải tuyệt đối; bộ chạy giả không đổi cwd nên không bắt được — test phải chdir và kiểm `os.path.isabs` trên lệnh thật gửi đi. Chuỗi lệnh `git commit && ...` dừng im lặng khi thiếu git identity: luôn `git log` kiểm tra sau khi commit.
📝 Đầu phiên phải so `git log` với PROGRESS.md: M2/M3 đã commit nhưng PROGRESS vẫn ghi 'chỉ có plan' (đã gặp ở K2/K6 trước đó) — làm theo PROGRESS sẽ code lại phần đã xong. Đọc source upstream (`inference_propainter.py`, `requirements.txt`, `download_util.py`) trước khi viết script cài: phát hiện `tqdm` bị import mà không có trong requirements; tên tham số/thư mục đầu ra của runner khớp thật. Lỗi của một bước phụ tuỳ chọn (ProPainter) không được làm hỏng cả lượt xử lý dài: cảnh báo + chạy tiếp, riêng chế độ thay thế bước che sub thì phải có đường lùi (blur) để sub gốc không bị lộ. Mutation check bắt được lỗ hổng test: bỏ checkbox khỏi autosave vẫn xanh vì các ô số đã tự kích hoạt lưu — phải có test chỉ đụng đúng widget đó.
📝 Chốt cách người dùng muốn che (chỉnh tay, suốt video) trước khi cải tiến thuật toán dò: cách đơn giản đã bỏ được cả ba lỗi đo được (lệch khi đổi tốc độ, mờ cả video khi >60 câu, không che khi dò hụt). Công cụ canh vị trí phải xem trên video CHƯA che. Lệnh shell không được chờ stdin (`cat >` không có đầu vào làm treo 10 phút).
📝 Dữ liệu đáp án phải được kiểm chứng trước khi dùng làm thước đo: lần dựng đầu cho dải chữ 'trên' nằm giữa khung (force_style `Alignment=8` ra giữa, phải dùng 6 theo hệ SSA cũ của ffmpeg) và video dọc bị ngắt 3 dòng vì cỡ chữ theo h/288 quá to; `build_case` giờ chặn đáp án sai vị trí/số dòng. Filter `gradients` không nhận `speed=0` (tối thiểu 1e-5). Mutant sống sót phải được ghi là 'tương đương' chỉ khi giải thích được vì sao (ở đây bước gộp thứ hai bù lại), không được lờ đi. Connector GitHub chỉ-đọc báo 403 khi ghi: kiểm tra quyền ghi sớm, và `git am` phải dùng `--keep-non-patch` để giữ tiền tố `[J0x]`.
📝 `QTimer.singleShot` trong `__init__` của cửa sổ vẫn chạy ở test sau (deleteLater không được processEvents xử lý) và đọc `output/` thật; lỗi chỉ lộ trên máy có video thật trong `output/`.
📝 Test Linux nên chạy bằng FFmpeg 7 (`pip install imageio-ffmpeg`, symlink thành `ffmpeg` đầu PATH): 4 lỗi 'môi trường cũ' biến mất, đường xuất thật được kiểm chứng. Thêm thuộc tính mới vào `export()` phải chạy cả bộ test vì fixture dùng project giả `object()`.
📝 So `git log` với PROGRESS.md đầu phiên: K2/K6 đã commit mà chưa tick, làm theo "Bước tiếp theo" sẽ code lại. Thêm widget vào cột hẹp phải đo/chụp màn hình: test logic xanh nhưng ô mới làm cột rộng thêm 65px.
📝 Đồng bộ hai chiều giữa hai widget (tab Chỉnh ↔ tab Xem trước) chỉ cần MỘT guard ở phía phát tín hiệu (`_style_guard` quanh `setValue` khi nhận giá trị từ ngoài) cộng việc Qt không phát `valueChanged` khi giá trị không đổi; test 'round trip' + mutation bỏ guard chứng minh không lặp vô hạn. Khi script sửa file gồm nhiều `rep`, phải kiểm tra `git status`/`diff` sau khi chạy: lần đầu tôi quên `write_text` nên không file nào đổi mà không có lỗi nào báo.
📝 Test dùng file thật trong thư mục tạm phải nhả MỌI handle (QMediaPlayer + thread ffmpeg nền như `MediaPrepWorker`, `cancel()` chỉ đặt cờ) trước khi xóa: Linux cho xóa file đang mở nên không lộ, Windows báo `WinError 32`. Test chạy xanh ở Linux chưa chứng minh xanh ở Windows với fixture có file/process; phải ghi rõ 'chưa chạy lại trên Windows' thay vì tự nhận xong.
📝 Một lỗi 'đọc sai khóa dict' (`video_h` vs `video_height`) bị che bởi `or <fallback>` nên không báo lỗi mà tính sai âm thầm; fallback thứ hai (kích thước khung đang phát) lại là proxy 480p nên sai thêm. Khi viết test hồi quy, tự tính tay con số kỳ vọng của code ĐÚNG và của code LỖI trước (ở đây 33px vs 21px, 13px vs 30px) rồi mới chạy: test fail đúng số dự đoán chứng minh hiểu đúng nguyên nhân. Cũng phải test đường `load_path` thật (video ffmpeg thật) chứ không chỉ hàm layout, vì mutation 'không gán `_probed_video_dims`' mới lộ ra phần test layout thuần không bắt được.
📝 Với QLabel wordWrap, `adjustSize()` không cho bề rộng 'tối đa còn vừa' mà theo tỉ lệ khung, nên câu ngắn vẫn bị chẻ dòng; phải tự tính bề rộng. Khi tự đo chữ phải dùng `QFontMetricsF` + `ceil`: `QFontMetrics.horizontalAdvance` (int) cắt phần lẻ làm label hẹp hơn chữ và vẫn ngắt oan (đo 49% ca). Test chỉ dùng vài cỡ chữ có thể 'xanh may mắn' (px=18/20/28 xanh, 14/22 đỏ) → phải quét nhiều cỡ. Mutation check thật sự có ích: nó cho thấy một biên an toàn (`WRAP_SAFETY_PX`) mà test không chứng minh được là cần; ghi rõ thay vì tự nhận. Và đừng ghi 'sandbox không có X' khi chưa thử `pip install X`.
📝 Khi chủ repo báo triệu chứng mới (sub Việt xuống dòng sớm) mà chưa tái hiện được, chỉ ghi giả thuyết có nguồn (file/dòng đã đọc) và đặt BƯỚC ĐO trước bước sửa: số dòng của libass phụ thuộc cỡ chữ (nhân `h/288`), lề và kiểu ngắt dòng; đổi `force_style` theo cảm giác có thể làm lệch diện mạo video xuất mà không chữa đúng nguyên nhân.
<!-- 📝 ... -->
📝 Giả thuyết về hành vi ffmpeg/libass phải ĐO bằng render thật trước khi đưa vào plan: `subtitles` + `force_style` với SRT nhân `FontSize`/`MarginV` theo `chiều_cao/288` (đo 2026-12-05: 1920x1080, FontSize=32, MarginV=50 → chữ cao 76px, cách đáy 209px), không phải pixel video. Mọi chỗ tự vẽ lại phụ đề (overlay Qt) phải dùng chung một hàm tính hình học với đường burn, và được đối chiếu với khung FFmpeg thật. Hai bên trao đổi qua file (`render_meta.json`) phải dùng cùng tên khóa: bên ghi `video_height`, bên đọc `video_h` → mất dữ liệu mà không báo lỗi.
📝 Khi một bước "retime" thay dữ liệu đo được bằng dữ liệu suy ra từ nguồn khác (che sub theo thời gian câu dịch thay vì thời gian sub gốc hiện), phải kiểm tra cả trục thời gian của filter chạy sau đó (`enable` chạy trước `setpts`), vì mỗi bước có thể dùng một gốc thời gian khác nhau.
📝 Luật dùng cho nhiều prompt phải nằm ở một hằng số chung (`translation_style.py`), không chép tay vào từng prompt. Prompt cũng phải được chạy thử: lần chạy bằng AI độc lập cho thấy giới hạn độ dài cứng làm AI cắt cả giới từ. Đầu phiên phải so PROGRESS.md của nhánh feature với `main`: ở đây `main` mới hơn, đọc riêng nhánh feature sẽ làm nhầm F2 đã hoãn.
📝 Mục "Bước tiếp theo" phải được cập nhật ngay khi thêm phần mới (E đã thêm nhưng mục này vẫn trỏ sang D). Test hành vi gộp câu cần dữ liệu đủ sát nhau để cách gộp cũ thật sự gộp, nếu không test không chứng minh được gì. Test Qt chạy được trên Linux offscreen bằng cách stub `winsound/torch/whisper/cv2/yt_dlp/tkinter` qua `sitecustomize.py` đặt ngoài repo.
📝 Bảng review: hàm thuần `review_table.py` giữ nguyên giá trị gốc khi ô không bị sửa (ngưỡng > nửa ms, vì ô hiển thị `mm:ss.mmm`), nên mở bảng rồi bấm Tiếp tục không làm lệch timing. Khi `_continue_after_review` bắt đầu gọi `workflow.save_reviewed_segments`, test cũ phải patch `src.qt_app.save_reviewed_segments`. Chạy test Qt phải dùng Python của `venv` (Python hệ thống không có PySide6).
📝 `process_video` đã có checkpoint theo bước (kèm `segs_vi` dạng JSON) → điểm dừng review chỉ cần 1 cờ `stop_after_translate` + 2 hàm đọc/ghi checkpoint, không cần tách pipeline. Test `process_video` phải patch `_log_runtime_memory`/`release_tts_resources` để không phụ thuộc torch/psutil. Test UI: ô giọng (`voice`) rỗng sẽ làm `_start` thoát sớm — phải `setCurrentText` trước.
📝 Khi xóa code chết: grep tên hàm là chưa đủ — phải grep cả các thuộc tính `self.xxx` do khối đó tạo (ở đây 18 thuộc tính) và chạy pyflakes trước/sau để bắt import thành thừa. So kết quả test với baseline (git stash) mới phân biệt được lỗi môi trường với lỗi do mình gây ra.
📝 `load()` của TimelineEditor còn được gọi tự động khi đổi tab (`_switch_page` index 3) → báo lỗi bằng hộp thoại modal ở đó sẽ bật mỗi lần mở tab; tách nút Tải thành slot riêng để chỉ nó hiện hộp thoại. Logic quyết định thông báo nên là hàm thuần (không Qt) để unit test được ở môi trường Linux.
📝 Test import `src.modules.*` kéo theo cả workflow (cv2, torch...) nên phải cài đủ requirements trước khi chạy test translator.

📝 Phiên S: tiến trình con thừa hưởng biến môi trường của run.bat (HF_HOME, TEMP) — mở app ngoài phải dọn trước. Test vòng chờ phải luôn truyền đồng hồ giả, nếu không mutation treo 10 phút và để lại file đang bị sửa.
