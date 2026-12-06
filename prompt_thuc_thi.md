# Prompt thực thi — dubbing-extractor (xhiep/dubbing-extractor)

Rule bắt buộc: Plan trước code sau. Sai hướng giữa chừng → dừng, plan lại, không cố đấm ăn xôi. Việc độc lập → tách sub-agent riêng, context sạch. Mỗi task xong → 📝 Lesson learned. Chưa test (chạy thật + log) = chưa xong.

## A. translator.py — tách câu + timing thật + dấu câu cuối
- Giữ `words` (word-timestamps) xuyên suốt từ Whisper → segment output (đã có sẵn, verify bằng print 1 segment thật trước khi sửa gì).
- 1 lần gọi AI/batch, yêu cầu trả JSON: `{"sentences":[{"text":"...", "src_word_start":N, "src_word_end":N}]}`. Input gửi AI: original đã đánh index từng từ `[0]word [1]word...`.
- Mỗi "text" bắt buộc kết thúc dấu câu (`.!?…`); AI quên → auto thêm trong `_clean_translated_line`.
- Tính `start/end` thật = `words[src_word_start]["start"]` → `words[src_word_end]["end"]`.
- Validate bắt buộc: index hợp lệ, tăng dần, có words → nếu fail (bất kỳ lý do) **fallback**: chia theo tỉ lệ ký tự câu dịch trong khoảng thời gian segment gốc. Không bao giờ crash vì lỗi mapping.
- Thêm field `timing_source: "word_map" | "ratio_fallback"` vào mỗi segment con — dùng cho bước review UI (mục C).
- Google Translate fallback (không có AI key): **giữ nguyên hành vi cũ**, không tách câu, không mapping.
- Test: segment giả 3 câu ghép, words giả → verify ra 3 segment con, tổng thời lượng = segment gốc, mỗi câu có dấu câu cuối; test case AI trả index sai → verify fallback tỉ lệ ký tự chạy đúng, không crash.

## B. audio_dubber.py — tắt auto tăng tốc TTS
- Thêm `allow_speedup: bool = False` (mặc định False) vào `_fit_dub_segment_sync` và `render_dubbed_outputs`.
- `allow_speedup=False` → luôn `_keep_natural_segment` (giữ nguyên tốc độ), kể cả khi audio tràn khung — giữ nguyên cơ chế `cursor` đẩy sang + log cảnh báo "chỉnh thêm trên Timeline" như hiện có.
- **Không đụng** `_fit_segment_duration` (dùng bởi Timeline Editor / `render_timeline_outputs`) — nơi đó giữ nguyên hành vi cũ.
- Test: segment TTS dài hơn khung, `allow_speedup=False` → verify không có `atempo` filter áp dụng, audio giữ nguyên tốc độ.

## C. qt_app.py — điểm dừng review (có thể bật/tắt) + sửa lỗi "Tải" timeline
- Thêm checkbox "Dừng lại để kiểm tra bản dịch trước khi lồng tiếng" (`review_before_dub`), mặc định **bật**, đặt cùng khu vực `enable_dub`/preset giọng.
- Tách `_start()`: giai đoạn 1 luôn chạy step1→step2→step3 (dịch+tách câu).
  - Nếu `review_before_dub=True` → DỪNG, hiện bảng review, chờ bấm "Tiếp tục xử lý" mới chạy step4→step7.
  - Nếu `review_before_dub=False` → chạy nối tiếp step4→step7 ngay, không dừng, không hiện bảng (vẫn giữ nguyên các cải tiến nền ở mục A/B).
- Hiện bảng review `segs_vi`: start/end/text, tô màu/đánh dấu rõ các dòng có `timing_source="ratio_fallback"` (rủi ro cao, cần người xem kỹ) khác với `"word_map"`.
- Cho sửa tay trực tiếp trong bảng. Nút "Tiếp tục xử lý" → chạy step4→step7 với segs_vi đã xác nhận.
- **Dọn code chết trùng lặp trong `StudioWindow`**: xóa `_dub_timeline_page`, `_load_dub_timeline`, `_save_dub_timeline`, `_export_dub_timeline`, `_select_timeline_entry`, `_update_timeline_entry`, `_write_timeline_row`, `_render_timeline_frame`, `_play_timeline_entry`, `_play_timeline_video_excerpt`, `_stop_timeline_at_cue_end` — không được gọi ở đâu (`_build()` dùng `TimelineEditor` class riêng trong `views/timeline_editor.py`, không dùng các hàm này).
- **Sửa lỗi gốc "bấm Tải không hiện gì"**: `TimelineEditor.load()` báo lỗi mập mờ khi thiếu `dub_timeline.json`. Nguyên nhân thường gặp: chưa tick "Tạo video lồng tiếng Việt" (`enable_dub=False`) khi xử lý → file chưa từng được tạo. Đổi thông báo rõ: "Chưa có timeline lồng tiếng — bật 'Tạo video lồng tiếng Việt' ở tab Lồng Tiếng rồi Xử lý lại", kèm log đường dẫn đang tìm.
- Đọc `src/helpers/preview_helpers.py::resolve_latest_srt_output` trước khi sửa, để hiểu vì sao tab Xem trước load được mà tab Chỉnh lồng tiếng không — xác nhận đúng giả thuyết trước khi code.

## D. Dọn code UI Tkinter chết (độc lập, làm riêng branch)
- Xác nhận trước: `main.py::launch_gui()` không bao giờ được gọi (entry point thật là `launch_qt()`). `qt_app.py` chỉ import: `components.machine_status`, `helpers.preview_helpers`, `views.timeline_editor`, `config`, `modules.*`, `utils.*`.
- Xóa (chỉ dùng bởi `launch_gui()` chết): `src/components/ui/`, `src/components/layout/`, `src/components/hooks/`, `src/components/toast.py`, `loading.py`, `animations.py`, `enhanced_progress.py`, `examples.py`, `README.md`; `src/controllers/` (toàn bộ); `src/views/adjust_view.py`, `dub_view.py`, `log_view.py`, `source_view.py`; `src/helpers/event_handlers.py`, `pipeline_helpers.py`, `state_helpers.py`; `main.py::launch_gui()` + `_apply_ttk_theme()`.
- Giữ: `components/machine_status.py`, `views/timeline_editor.py`, `timeline_canvas.py`, `helpers/preview_helpers.py`, `timeline/` (toàn bộ).
- Cần kiểm tra thêm trước khi xóa: `components/theme.py`, `src/types/` — chưa xác nhận có dùng thật hay không.
- Xóa theo nhóm nhỏ + chạy thử `python main.py` sau mỗi nhóm (không xóa 1 lượt). Dùng branch riêng, không thẳng tay trên main.

## I. Prompt dịch AI — đúng ngữ cảnh xưng hô + đúng văn phong tiếng Việt (yêu cầu 2026-12-05)
- Áp dụng cho MỌI prompt dịch/sửa dịch, cả khi xuất cho Gemini lẫn bước khác: `huong_dan_cho_AI.txt` (xuất để AI sửa bản dịch), `prompt_gemini_dich.txt` (xuất khi Google 429), system prompt của đường API (`translator.py::_build_ai_system_prompt`).
- Luật xưng hô + văn phong chỉ viết ở MỘT chỗ: `src/utils/translation_style.py` (`VIETNAMESE_STYLE_RULES`, `DUBBING_FIT_RULES`). Prompt mới phải dùng lại, không chép tay.
- Không được đổi hợp đồng với app: đủ id, không gộp/tách dòng, mỗi dòng có dấu kết câu, chỉ trả JSON.
- Google Translate không nhận prompt: muốn sửa xưng hô cho bản Google phải xuất file cho AI ngoài.
- Test: `tests/test_translation_prompts.py`.

## Thứ tự & test bắt buộc
1. A trước (rủi ro/phức tạp nhất) → test unit kỹ.
2. B song song, độc lập.
3. C sau khi A xong (cần field `timing_source`).
4. D làm riêng, độc lập hoàn toàn với A/B/C.
5. Test end-to-end bắt buộc trước khi báo xong: chạy video thật có bật lồng tiếng → xác nhận `dub_timeline.json` được tạo → tab Chỉnh lồng tiếng bấm Tải phải hiện bảng clip đúng, không "im lặng". Chạy lại case không bật lồng tiếng → xác nhận thông báo lỗi rõ ràng thay vì mập mờ. Test luồng dịch tách câu → review → tiếp tục → lồng tiếng, xác nhận câu không bị gộp ngược, không tự tua tốc độ.
6. Môi trường không có GUI thật (Qt cần display) → test tối đa phần logic tách được khỏi Qt bằng unit test; phần nào bắt buộc cần bấm tay trên Windows thật thì nêu rõ cho người dùng tự xác nhận, không tự nhận "đã xong" khi chưa kiểm chứng được.
