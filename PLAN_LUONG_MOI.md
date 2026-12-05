# Kế hoạch luồng mới (phần U) — chốt 2026-12-05, CHƯA CÓ DÒNG CODE NÀO

Nhánh: `feature/ai-translate-timeline-rework`. Quy tắc như PROGRESS.md: plan trước code sau, mỗi bước nhỏ xong + test thật pass → 1 commit `[Un]`, cập nhật PROGRESS.md trước khi dừng.

## Mục tiêu (chủ repo quyết định 2026-12-05)
Dựng một lần, chỉnh nhiều lần, render một lần: sau khi dịch xong thì tạo giọng từng câu, mở tab Biên tập với đủ video + sub + clip giọng để chỉnh hết (cả giọng), mọi thay đổi chỉ làm lại phần bị đổi; bước nặng (che sub, ghi sub, trộn giọng, mã hóa) chạy lúc Xuất.

## RÀNG BUỘC BẮT BUỘC: tab Biên tập và video xuất phải KHỚP
- Vị trí, cỡ chữ, ngắt dòng sub trong tab Biên tập phải theo đúng hình học libass như video xuất (đã có hàm dùng chung từ K2: `subtitle_burner.project_layout_to_frame` / `build_burn_force_style`; mọi chỗ mới phải dùng lại, KHÔNG tự tính riêng).
- Vùng che (dải mờ/đen, ô đen đầu khung) khi dời sang bước Xuất: tab Biên tập phải cho thấy đúng kết quả sẽ xuất. Qt không vẽ lại được blur của FFmpeg → dùng khung dựng bằng chính filter của FFmpeg (nút 'Khung thật', K4) và/hoặc lớp phủ có ghi rõ là xấp xỉ.
- Thời gian clip giọng trong editor = thời gian trong video xuất (cùng một hàm dựng timeline; không có hai cách tính).
- Nghiệm thu: test golden — dựng khung từ editor và khung từ file xuất tại cùng mốc thời gian, so sánh vị trí sub + vùng che (sai số cho phép ghi rõ). Chưa có test này pass thì chưa được báo 'khớp'.

## Thứ tự làm (mỗi mục độc lập dùng được, quay lại được)
- [ ] U1 (= R1). Sửa lỗi hình bị thay: `step1_prepare` chuyển (`shutil.move`, cùng ổ đĩa nên chỉ đổi tên) `raw_video` tải về từ `output/_temp` vào thư mục output của chính video đó (`video_goc.<đuôi>`), cập nhật `raw_video` trong checkpoint; video chọn từ file cục bộ giữ nguyên đường dẫn gốc. Kiểm tra `utils/render_preview.keep_original_video` (chưa đọc) để bước 4 không sao chép trùng/ghi đè sai. Test thật: 2 nguồn liên tiếp, video 1 dừng ở review, xử lý nguồn 2, tiếp tục nguồn 1 → hình vẫn đúng video 1; kèm mutation check (bỏ bước chuyển → test phải fail).
- [ ] U2 (= R2). Khi nạp checkpoint kiểm tra `raw_video`, `final_video`, `raw_audio` còn tồn tại; thiếu thì báo rõ và quay về bước phù hợp (hàm thuần + unit test).
- [ ] U3 (= R3). Bước 3 trả rỗng (video không có lời) → báo rõ thay vì 'HOÀN TẤT'.
- [ ] U4. Lưu giọng theo từng câu (mỗi câu một WAV, khóa `(nội dung, giọng, tham số)`); sửa một câu chỉ tạo lại câu đó. CẦN ĐỌC TRƯỚC: `src/modules/tts/audio_dubber.py` (hiện `render_dubbed_outputs` gom/dựng clip thế nào), `views/timeline_editor.py` (nút tạo lại giọng hiện làm gì).
- [ ] U5. Dời bước che sub (bước 4) về lúc Xuất; editor xem trên `video_goc` + khung thật. Đụng `workflow.step4_cover`, `process_video`, `timeline/export.py::export_timeline_project`.
- [ ] U6. Mở tab Biên tập sớm sau khi tạo giọng (cho phép mở khi mới có một phần giọng đối với video dài).
- [ ] U7. Test golden editor ↔ video xuất (ràng buộc ở trên) + chạy thật trên Windows.

## Việc còn mở, KHÔNG nằm trong U (xem PROGRESS.md)
S5 (Windows), T (giọng trễ dần — luồng mới giúp thấy sớm nhưng chưa phải là bản sửa), I (Gemini thật), 'Test end-to-end cuối cùng', D7.

## Chưa kiểm chứng
Chưa đọc `audio_dubber.py`, `timeline_editor.py`, `render_preview.py`, `srt_generator.py` → độ khó của U4–U6 là ước lượng. Hai điểm phụ (checkpoint không lưu tham số render; thời gian đã nhân offset/scale/speed ở bước 3) cần chủ repo chọn hướng, chưa sửa.
