# Chuyển app lồng tiếng sang Rust

Đích: thay hẳn app Python. Giao diện theo app Auto Insertion (`E:\auto-insertion\rust-app`): `ui.rs`, `kinh.rs` chép từ đó.

| Phần | Trạng thái |
|---|---|
| Giao diện, thiết lập, danh sách phim, bảng xem bản dịch | Rust |
| Timeline: đọc/ghi, hoàn tác, kéo, cắt, tách, tự khớp, dồn, hít | Rust, đối chiếu với bản Python bằng `core/tests` |
| Xem khung hình, phát thử (60 giây mỗi lần), sóng âm mọi track, kéo thả trên dòng thời gian | Rust + ffmpeg, thử bằng chuột giả lập trong `app/src/tests.rs` |
| Điều phối các bước, tải video, dịch AI, gọi VoiceStudio, lồng tiếng, trộn tiếng, xuất | Rust, `engine/` (`dub-engine.exe`) |
| Đọc chữ trên hình (PP-OCRv4 qua onnxruntime), ghép với lời nghe được, dò logo và chữ trôi | Rust, model ở `models/` |
| Nghe lời (`hear.rs`): whisper.cpp, chạy `models/whisper/whisper-cli.exe` | Rust gọi chương trình ngoài, model ggml |
| Tách nhạc HDemucs (`hear.rs`), xoá logo và chữ trôi LaMa (`inpaint.rs`) | Rust, onnxruntime + DirectML |
| Kiểm tra trước khi đăng (`check.rs`): khớp tiếng, tiếng Trung lọt, tự rút gọn câu trễ, mức trộn | Rust, chạy tự động trong quy trình và lúc Xuất |
| Kênh YouTube (`yt.rs`), tìm phim (`find.rs`), chữ ảnh bìa (`thumb.rs`) | Rust, dòng lệnh `dub-engine` (gõ `dub-engine -h` để xem) |
| Google Dịch | bỏ, chỉ dịch bằng AI |

Đối chiếu với bản Python (23/12/2026): lồng tiếng phim 762 câu giống từng byte; dò logo 3 phim giống hệt; đọc chữ cùng một đoạn 5 phút giống 55/58 câu. Bước AI (24/12/2026): tách nhạc GPU so CPU 80 dB, 100 giây tiếng mất khoảng 3 giây; whisper.cpp large-v3 nghe 5 phút tiếng mất 35 giây; miếng vá logo lệch trung bình 0,5/255, lớp phủ chữ trôi lệch 0,02/255, mặt nạ giống hệt.

- Build: `bash rust/chay.sh build --release` → `E:\dubbing-extractor\rust-target\release\dubbing-studio.exe`.
- Kiểm tra: `bash rust/chay.sh test --release`; chụp mọi màn hình: `bash rust/anh.sh`.
- Hai app dùng chung `config.json` và `output/`; đừng mở cùng một phim ở cả hai cùng lúc.
- `models/` là đường nối sang `E:\dubbing-extractor\models`, không nằm trong git. Tạo lại model: `rust/models/{whisper_ggml,hdemucs_onnx,lama_onnx}.py` (chạy bằng `venv` của app Python).
- Bẫy: đừng so tách nhạc với bản Python chạy GPU; torch trên RTX 5060 chia sai (cộng các phần lại sát tiếng gốc 13 dB, CPU 30 dB).
- Bẫy: HDemucs trên DirectML phải tắt gộp đồ thị (`ep.dml.disable_graph_fusion`), không thì chạy êm mà ra tiếng sai hẳn; biến đổi phổ phải viết bằng nhân ma trận, tích chập ngược nhân 4096 làm hết bộ nhớ GPU.
- `GPU_LOCK_NAME=<tên>`: nghe lời, tạo giọng, xoá logo tự xếp hàng theo `gpu-lock.md`.
- Đo tay trên phim thật (bài thử `--ignored` trong `engine/src`): `doc_that`, `logo_that`, `nghe_that`, `tach_that`, `do_tung_khau`.
