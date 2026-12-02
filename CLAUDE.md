# Dubbing Extractor v2 — Claude Context

## Khởi động Claude
```
cd C:\Users\xhiep\Downloads\dubbing-extractor
claude --dangerously-skip-permissions
```

## Chạy app
```
scripts\run.bat
# hoặc trực tiếp:
venv\Scripts\python.exe main.py
```

## ffmpeg
- Không có ffmpeg trong PATH hệ thống
- ffmpeg nằm tại: `C:\Users\xhiep\Downloads\dubbing-extractor\bin\ffmpeg\ffmpeg.exe`
- Dùng PowerShell để gọi: `powershell.exe -Command "& 'C:\Users\xhiep\Downloads\dubbing-extractor\bin\ffmpeg\ffmpeg.exe' ..."`

## Cấu trúc chính
- `main.py` — entry point; launches the PySide6 Qt shell (`src/qt_app.py`)
- `src/qt_app.py` — `StudioWindow` PySide6 shell và các tab chính (`Xử lý`, `Xem trước`, `Lồng tiếng`, `Chỉnh lồng tiếng`, `Nhật ký`)
- `src/views/timeline_editor.py` & `src/views/timeline_canvas.py` — editor timeline đa track kiểu CapCut (V1, S1, A1, A2, waveform, inspector, playback đồng bộ)
- `src/timeline/` — domain thuần Python & media engines (`model.py`, `commands.py`, `autofit.py`, `snapping.py`, `peaks.py`, `proxy.py`, `mixer.py`, `playback.py`, `export.py`)
- `src/views/log_view.py`, `src/controllers/`, `src/helpers/` — các view/controller/helper phụ trợ
- `src/modules/workflow.py` — pipeline xử lý video (download → transcribe → translate → render)
- `src/modules/tts/` — VoiceStudio / VieNeu-TTS + `audio_dubber.py` (xuất audio/video/SRT cho cả v1 & v2)
- `src/components/` — custom UI components
- `src/utils/logger.py` — structured logging with rotation

## Pipeline workflow (process_video)
Bước 1: Tải video (yt-dlp) hoặc dùng file local
Bước 2: Transcribe (Whisper, chạy CPU — RTX 5060 chưa được PyTorch hỗ trợ)
Bước 3: Dịch sang tiếng Việt (Google Translate)
Bước 4: Che phụ đề gốc (blur/blackbar/none)
Bước 5: Xuất SRT, script, song ngữ
Bước 6: Burn sub vào video (optional)
Bước 7: Lồng tiếng VieNeu-TTS (optional)

## Code Quality Improvements (Phase 4)

**Logging:**
- Structured logging với RotatingFileHandler
- Log file: `output/app.log` (10MB max, 3 backups)
- Log levels: DEBUG, INFO, WARNING, ERROR, CRITICAL

**Error Handling:**
- Specific exception types thay vì bare `except Exception:`
- Logging với context cho tất cả errors
- Network errors, FFmpeg errors, GPU errors được handle riêng

**Type Hints:**
- Type hints đầy đủ cho tất cả public APIs
- mypy configuration cho static type checking
- IDE autocomplete và documentation cải thiện

**Documentation:**
- Google-style docstrings cho tất cả public functions
- Args, Returns, Raises sections đầy đủ
- Context managers cho resource cleanup

## View Extraction (Phase 5)

**Legacy Views (src/views/):**
- Extracted all tab UI code from main.py to separate view classes
- Each view builds and returns a configured tk.Frame
- Views are pure UI - no business logic

**Legacy architecture:**
- main.py: legacy Tk window code retained for reference
- Views: Tab UI structure (LogView, DubView, SourceView, AdjustView)
- Controllers: Event handlers (thin wrappers)
- Modules: Business logic (workflow, TTS, downloader)

**Benefits:**
- Complete MVC separation
- Each tab is independently maintainable
- UI code organized by feature

## Tính năng hiện tại

**Hai chế độ xử lý video:**
1. **Monolithic mode** (nút "Bắt Đầu Xử Lý"): Chạy toàn bộ pipeline một lần
2. **Step-by-step mode** (7 nút "Bước 1-7"): Chạy từng bước riêng, có thể edit SRT giữa chừng

Cả hai mode đều sử dụng các step functions (step1-7) trong `workflow.py`.
Step-by-step UI đã hoàn chỉnh với pipeline_state tracking và SRT editor.

Backup đã có tại: `C:\Users\xhiep\Downloads\dubbing-extractor-backup-20260423_1630`

## Lưu ý code
- Comment tiếng Việt OK, nhưng tên biến/hàm phải tiếng Anh
- Không sửa trực tiếp `config.json`, `cookies.txt`, thư mục `venv/`, `bin/`, `output/`
- GPU: RTX 5060 (sm_120) — Whisper dùng CPU, NVENC encoding hoạt động tốt

## Timeline editor v1.1

Current branch `feature/timeline-editor`. Multi-track CapCut-style editor is implemented in `src/timeline/` + `src/views/timeline_editor.py` + `src/views/timeline_canvas.py`, mounted in `src/qt_app.py` (`_dub_timeline_page` kept as fallback).

📝 Lesson learned:
- Thiết bị audio Windows WASAPI mặc định từ chối `24kHz mono Int16` (`48kHz stereo Float32` là `preferredFormat()`); playback mixer cần xuất theo `preferredFormat()`.
- Sửa drift bằng `QMediaPlayer.setPosition()` liên tục gây re-seek khựng video; dùng `QAudioSink` master clock (`processedUSecs() - latency`) + `setPlaybackRate(0.98..1.02)` theo EMA giữ drift <=40ms qua 5 phút chỉ với 1 lần điều chỉnh.
- `numpy.load(..., mmap_mode="r")` giữ file lock `WinError 32` trên Windows nếu dtype trùng khớp; mảng peaks kích thước nhỏ nên load trực tiếp vào RAM.
- Tách rạch ròi `Clip.start_ms` và `target.{start_ms, end_ms}` trong domain model v2 để giữ nguyên cửa sổ subtitle gốc khi kéo/trim/autofit clip.

## UI Tauri (ui/) — test headless
- `cd tests/ui && npm install && npm test` — chạy jsdom smoke test cho `ui/app.js` (18 test: tab, nút, voice, preview, timeline, snap/ripple, multi-select, phím tắt, nghe thử A2, nhật ký).
- Chạy lại sau MỖI lần sửa `ui/app.js`. Đừng commit khi test fail.

📝 Lesson learned (Tauri UI):
- Commit `6d2c6a5` làm mất toàn bộ phần đầu `ui/app.js` (`$`, `A`, `rpc`, `toast`, canvas...) → `ReferenceError` ở top-level module khiến mọi nút chết mà không có cảnh báo nào khác. Luôn smoke test headless trước khi commit.
- Khi chọn ứng viên snap, chỉ xét ứng viên thật sự bắt dính; chọn "gần vị trí gốc nhất" sẽ luôn trúng ứng viên không snap.
- Nghe thử A2 trong UI Tauri dùng Web Audio (clip qua RPC `timeline_prepare_clip_audio` = atempo giữ cao độ; Mute/âm lượng/Ducking 0.25 áp dụng khi phát). Đồng bộ audio↔video theo đồng hồ riêng, có thể lệch nhẹ khi video giật; Qt dùng audio làm master clock.
- `build_options`/`configure_ai_translation`/`subtitle_at` nằm ở `src/utils/run_options.py` (không phụ thuộc Qt); thiếu thông số phụ đề từng gây `KeyError` làm hỏng tác vụ từ UI Tauri. Test: `python -m unittest tests.test_run_options`.

