# Dubbing Extractor — Claude Context

Chỉ dùng Rust (người dùng đặt 25/12/2026). App Python đã gỡ, còn trong lịch sử Git (`c0e42da` trở về trước). Không viết công cụ Python mới.

## Chạy
- App: `E:\dubbing-extractor\rust-target\release\dubbing-studio.exe` (biểu tượng "Xưởng lồng tiếng").
- Dòng lệnh: `E:\dubbing-extractor\rust-target\release\dub-engine.exe -h`, chạy từ thư mục dự án.
- Dựng / kiểm tra: `bash rust/chay.sh build --release` / `bash rust/chay.sh test --release`.
- ffmpeg: `bin\ffmpeg\ffmpeg.exe`.

## Cấu trúc
- `rust/core` — mô hình timeline, thiết lập, danh sách phim (thuần dữ liệu, có đối chiếu với bản Python cũ trong `tests/goc.json`).
- `rust/engine` — `dub-engine`: tải, nghe, đọc chữ, dịch, che, xoá logo, lồng tiếng, xuất, kiểm tra, YouTube, tìm phim, ảnh bìa.
- `rust/app` — giao diện egui.
- `models/` — đường nối tới `E:\dubbing-extractor\models`; phiên Ví Mỏng cũng gọi thư mục này, KHÔNG dời.
- Tình trạng từng phần và các bẫy: `rust/CHUYEN_RUST.md`.

## Lưu ý
- Comment tiếng Việt OK, tên biến/hàm tiếng Anh.
- Không sửa trực tiếp `config.json`, `cookies.txt`, `bin/`, `output/`; `venv/` và `.cache/` còn phiên Ví Mỏng dùng, chưa xoá.
- Không dùng Google Dịch.
- VoiceStudio là chương trình ngoài, tự mang Python của nó.
- Mirror Bilibili trả 403 khi xin cả file không có `Range`; tải từng mảnh 10 MiB thì được.
