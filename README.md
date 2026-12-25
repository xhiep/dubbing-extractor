# Dubbing Extractor (bản Rust)

App Windows biến video tiếng nước ngoài thành video có phụ đề và lồng tiếng Việt: tải video, tách nhạc, nghe lời và đọc chữ trên hình, dịch bằng AI, che phụ đề gốc và logo, lồng tiếng, biên tập timeline, xuất phim. Video nguồn luôn được giữ nguyên.

Từ 25/12/2026 dự án chỉ dùng Rust; app Python cũ còn trong lịch sử Git (commit `c0e42da` trở về trước).

## Chạy

- Mở app: biểu tượng **Xưởng lồng tiếng** ngoài màn hình, hoặc `E:\dubbing-extractor\rust-target\release\dubbing-studio.exe` (thư mục làm việc là thư mục dự án).
- Công cụ dòng lệnh: `E:\dubbing-extractor\rust-target\release\dub-engine.exe -h`.
- Dựng: `bash rust/chay.sh build --release`. Kiểm tra: `bash rust/chay.sh test --release`.

## Cần có

- `bin/ffmpeg/` (ffmpeg, ffprobe) và `yt-dlp` trong PATH.
- `models/`: đường nối tới `E:\dubbing-extractor\models` (whisper.cpp, HDemucs, LaMa, PP-OCRv4, onnxruntime).
- VoiceStudio bản desktop để tạo giọng (app tự mở ngầm; VoiceStudio tự mang Python riêng của nó).
- Dịch AI qua máy chủ kiểu OpenAI, khai trong Thiết lập của app.

Chi tiết từng phần: [rust/CHUYEN_RUST.md](rust/CHUYEN_RUST.md). `HUONG_DAN_SU_DUNG.md`, `PROGRESS.md` và `docs/` viết cho app Python cũ, chỉ để tra cứu.
