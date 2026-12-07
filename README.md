# Dubbing Extractor v2

Công cụ desktop (Windows, PySide6) biến video tiếng nước ngoài thành video có **phụ đề và lồng tiếng Việt**: tải video, nhận dạng giọng nói, dịch, che phụ đề gốc, ghi phụ đề mới và lồng tiếng. Video nguồn luôn được giữ nguyên.

## Tính năng

- **Tải video** từ Douyin, Bilibili, YouTube (yt-dlp) hoặc dùng file video có sẵn trong máy.
- **Tách giọng nói và nhạc nền** (HDemucs, chạy CUDA nếu có) trước khi nhận dạng, để Whisper nghe rõ hơn và để giữ nhạc nền riêng khi lồng tiếng.
- **Nhận dạng giọng nói** bằng Whisper (OpenAI), ưu tiên CUDA khi PyTorch dùng được GPU, nếu không thì chạy CPU.
- **Dịch sang tiếng Việt**
  - Mặc định: Google Translate.
  - Tuỳ chọn: **dịch AI** qua server tương thích OpenAI. Lượt 1 đọc cả video để lấy ngữ cảnh và xưng hô; lượt 2 dịch từng nhóm tối đa 50 câu, tự chia nhỏ nhóm nếu AI trả JSON hỏng hoặc bị cắt, và tự rơi về Google nếu AI lỗi (lý do lỗi hiện trong Nhật ký).
  - **Dịch thủ công**: khi dịch tự động bị dừng (ví dụ Google báo 429), xuất file để đưa cho Gemini, rồi nhập bản đã dịch và chạy tiếp.
- **Bảng kiểm tra bản dịch**: sửa thời gian và nội dung từng dòng trước khi lồng tiếng. Dòng tô vàng có thời gian ước lượng, rủi ro cao hơn nên cần xem kỹ.
- **Xử lý phụ đề gốc**: làm mờ, thanh đen hoặc giữ nguyên; canh dải che bằng tay cho khít.
- **Ghi phụ đề Việt vào video xuất** (tuỳ chọn) và xuất file SRT.
- **Lồng tiếng Việt** qua **VoiceStudio** chạy cục bộ (`http://127.0.0.1:3900`): chọn voice profile có sẵn, nghe thử ngay trong giao diện. App tự tìm và mở VoiceStudio nền khi cần.
- **Biên tập timeline** kiểu CapCut (tab *Biên tập video*): các track V1 (video), S1 (phụ đề), A1 (giọng gốc và nhạc nền), A2 (lồng tiếng) với dạng sóng; Snap, Ripple, Duck, tắt tiếng hoặc solo A2; Auto-fit khớp giọng vào cửa sổ phụ đề; Dồn giọng; Thêm sub; Nhận diện lại một khoảng bị sót sub; Tạo lại giọng cho từng clip; chỉnh âm lượng Giọng gốc, Nhạc, A2; chỉnh tốc độ video (0,50 đến 4,00x) khi xem trước. Có hoàn tác và làm lại.
- **Tiếp tục từ checkpoint**: mỗi bước lớn lưu `pipeline_checkpoint.json`, lỗi hoặc tắt app giữa chừng thì bấm *Xử lý* để chạy tiếp.
- **Xuất video** bằng FFmpeg, mã hoá GPU (NVENC) khi có, tự chuyển sang CPU nếu NVENC lỗi.

> Lưu ý về tốc độ video: ô **Tốc độ video xuất** ở tab *Xử lý* áp dụng khi xuất. Ô **Tốc độ video** ở tab *Biên tập video* hiện mới áp dụng cho xem trước, chưa áp dụng khi *Xuất* (đang làm dở, xem [PROGRESS.md](PROGRESS.md)).

## Cài đặt

### Yêu cầu

- Windows 10/11
- **Python 3.11** (đã thử trên 3.11.9; installer sẽ báo lỗi nếu venv dùng Python khác)
- GPU NVIDIA (khuyến nghị) cho Whisper, tách giọng và NVENC. Máy của chủ repo: RTX 5060 8 GB VRAM, 32 GB RAM (xem [CAU_HINH_MAY.md](CAU_HINH_MAY.md))
- RAM: 8 GB tối thiểu; 16 GB trở lên nếu dùng Whisper `large` hoặc xử lý video dài
- Kết nối mạng khi cài lần đầu (tải PyTorch khoảng 2,5 GB và FFmpeg)

### Cài nhanh

```bat
scripts\install.bat
```

Hoặc chạy thẳng installer (cần Python 3.11):

```bat
py -3.11 scripts\installer.py
```

Installer sẽ:

1. Tạo virtual environment trong `venv/`.
2. Tải bản FFmpeg static vào `bin/ffmpeg/`.
3. Cài các package trong `requirements.txt` (Whisper, PySide6, yt-dlp, OpenCV, Pillow, requests, numpy, psutil).
4. Cài PyTorch + TorchAudio CUDA (nightly `cu128`, để hỗ trợ RTX 50 series / Blackwell).
5. Đặt cache pip, HuggingFace, torch và thư mục tạm ngay trong thư mục dự án (`.cache/`, `.tmp/`).

Kiểm tra hệ thống sau khi cài:

```bat
venv\Scripts\python.exe scripts\system_check.py
```

### VoiceStudio (cho lồng tiếng)

Cần cài VoiceStudio bản desktop. Trong tab *Lồng tiếng*, chọn voice profile rồi bật lồng tiếng. App tự mở VoiceStudio chạy nền; nếu cổng 3900 bị chiếm, hãy giải phóng cổng rồi mở lại. Trọng số OmniVoice mặc định là CC-BY-NC, chỉ phù hợp mục đích phi thương mại.

## Sử dụng

```bat
scripts\run.bat
```

Hoặc: `venv\Scripts\python.exe main.py`

Giao diện có 4 tab:

| Tab | Việc làm |
|-----|----------|
| **Xử lý** | Chọn nguồn (URL hoặc file), mô hình Whisper, kiểu xử lý phụ đề gốc, tách nhạc nền, ghi phụ đề Việt, cấu hình dịch AI, bảng kiểm tra bản dịch, nút *Xử lý video* / *Tiếp tục xử lý* |
| **Biên tập video** | Timeline đa track: sửa phụ đề, vùng che, giọng, rồi *Xuất* video lồng tiếng |
| **Lồng tiếng** | Thiết lập và nghe thử VoiceStudio |
| **Nhật ký** | Tiến trình trực tiếp từng bước |

Luồng thường dùng:

1. Tab *Xử lý*: dán URL hoặc chọn file, chọn Whisper, bấm **Xử lý video**. App tải, tách giọng, nhận dạng và dịch.
2. Xem **Kiểm tra bản dịch**, sửa nếu cần, bấm **Tiếp tục xử lý**.
3. Tab *Biên tập video*: chỉnh phụ đề, vùng che và giọng lồng tiếng, rồi **Xuất**.

Mỗi lần xử lý tạo một thư mục trong `output/` (tên theo tiêu đề và thời gian). Bấm **Mở thư mục output** để mở nhanh. Video nguồn được giữ là `video_goc.*`; các file trung gian gồm `audio_giong_noi.wav`, `audio_nhac_nen.wav`, `file_sub_viet.srt`, `video_nen.mp4`, `video_ready.mp4`.

## Cấu hình

### Dịch bằng AI (tuỳ chọn)

Mặc định app dùng Google Translate. Để dịch nhanh và theo ngữ cảnh hơn, tích **Dùng API AI tương thích OpenAI** ở tab *Xử lý* và điền:

- **Endpoint**, ví dụ `http://localhost:20128/v1`
- **Model**
- **API key**

Thiết lập từ giao diện được lưu cục bộ trong `config.json` (file này nằm trong `.gitignore`, không đưa lên Git). Cách khác: tạo `.env` từ `.env.example` rồi điền `AI_TRANSLATION_BASE_URL`, `AI_TRANSLATION_API_KEY`, `AI_TRANSLATION_MODEL`; khi ô trong giao diện để trống thì app dùng giá trị trong `.env`. Khởi động lại app sau khi sửa `.env`. Không bao giờ commit key thật.

Server AI phải trả JSON thường (app gửi `stream: false`) và nên trả lời trong 180 giây mỗi yêu cầu. Model suy luận chậm (loại `xhigh`) có thể mất khoảng 100 giây cho một nhóm 50 câu. Thử nhanh cấu hình AI bằng:

```bat
venv\Scripts\python.exe scripts\check_ai_translate.py [so_segment]
```

### Biến môi trường (`.env`)

Sao chép `.env.example` thành `.env` rồi chỉnh. Các khoá chính:

```ini
WHISPER_MODEL=base        # tiny, base, small, medium, large
SOURCE_LANGUAGE=          # để trống = tự nhận dạng
TARGET_LANGUAGE=vi        # ngôn ngữ dịch
OUTPUT_DIR=output         # thư mục output
ENABLE_DUB=false          # bật lồng tiếng
DUB_SOURCE_VOLUME=0.18    # âm lượng giọng gốc khi lồng tiếng
DUB_MIX_MODE=nen_nho      # nen_nho | tat_goc
COOKIES_FILE=cookies.txt  # cookies cho yt-dlp
FFMPEG_PATH=              # để trống = tự tìm (bin/ffmpeg)
```

Thiết lập đặt trong giao diện (Whisper, kiểu che phụ đề, giọng, tốc độ…) được **tự lưu** vào `config.json`; không cần sửa tay file này.

### Mô hình Whisper

| Mô hình | Kích thước | Tốc độ | Chất lượng |
|---------|-----------|--------|------------|
| tiny    | 39M  | rất nhanh | thấp |
| base    | 74M  | nhanh | tạm được |
| small   | 244M | trung bình | khá |
| medium  | 769M | chậm | tốt |
| large   | 1,5G | chậm nhất | tốt nhất |

Chữ nhận sai nhiều thì dùng mô hình lớn hơn. Lưu ý: checkpoint được tìm theo nguồn video, nên chỉ đổi mô hình rồi bấm *Xử lý* **không** nhận dạng lại. Muốn nhận dạng lại, xoá `pipeline_checkpoint.json` trong thư mục `output/` của video đó (app sẽ tải và xử lý lại từ đầu).

## GPU

- **Whisper và tách giọng** dùng CUDA khi `torch.cuda.is_available()`, nếu không thì chạy CPU. RTX 50 series cần PyTorch nightly `cu128` (installer đã cài).
- **NVENC** cho mã hoá video, tự động chuyển sang libx264 (CPU) khi NVENC lỗi.
- Trước các bước nặng, app ghi lượng VRAM trống vào Nhật ký và cảnh báo khi có thể không đủ (chỉ cảnh báo, không chặn). VoiceStudio dùng chung GPU nên có thể làm thiếu VRAM cho Whisper.

## Xử lý sự cố

**Whisper quá chậm hoặc thiếu VRAM**: giảm cỡ mô hình (`large` → `medium` → `small`), hoặc đóng VoiceStudio trước khi nhận dạng.

**Lỗi tải video**: kiểm tra `cookies.txt`: đăng nhập website (Douyin/Bilibili), xuất cookies bằng extension (ví dụ EditThisCookie), lưu vào `cookies.txt` ở thư mục gốc.

**Dịch AI báo lỗi hoặc rơi về Google**: đọc dòng `! ... loi (...)` trong tab *Nhật ký* (nêu lý do như `timeout 180s`, `HTTP 4xx/5xx`, `loi ket noi`). Chi tiết hơn ở `output/app.log`. Nếu bạn đã khắc phục lỗi AI mà bấm *Xử lý* vẫn ra bản dịch Google, đó là do checkpoint đã qua bước dịch nên không dịch lại. Để dịch lại bằng AI mà giữ kết quả nhận dạng: sao lưu `pipeline_checkpoint.json` trong thư mục `output/` của video, đặt `"current_step": 2`, xoá các khoá `segs_vi` và `translation_progress`, giữ nguyên `segs`, rồi bấm *Xử lý*.

**Google Translate báo 429**: dùng dịch AI, hoặc *Xuất file để dịch* → dịch bằng Gemini → *Nhập bản đã sửa* → *Tiếp tục xử lý*.

**NVENC lỗi**: app tự chuyển sang CPU (libx264), không cần làm gì.

**VoiceStudio không chạy**: kiểm tra đã cài VoiceStudio bản desktop; nếu cổng 3900 bị chiếm, giải phóng rồi mở lại app.

## Phát triển

### Cấu trúc thư mục

```
dubbing-extractor/
├── main.py                 # Điểm vào: mở giao diện PySide6
├── src/
│   ├── qt_app.py           # Cửa sổ chính và các tab
│   ├── config.py           # Đọc .env và config.json
│   ├── modules/
│   │   ├── workflow.py     # Pipeline xử lý video (step1-step7)
│   │   ├── manual_translation.py  # Dịch thủ công (Gemini)
│   │   ├── downloader/     # Tải video (yt-dlp)
│   │   ├── transcription/  # Whisper, tách giọng, dịch
│   │   ├── video_processing/  # FFmpeg, che phụ đề, mã hoá
│   │   └── tts/            # VoiceStudio và ghép audio lồng tiếng
│   ├── timeline/           # Mô hình và engine của timeline (thuần Python)
│   ├── views/              # Tab Biên tập: timeline_editor, timeline_canvas
│   ├── components/, helpers/, utils/
├── scripts/                # install.bat, installer.py, run.bat, system_check.py, check_ai_translate.py
├── tests/                  # Test (unittest)
├── docs/                   # Tài liệu bổ sung
├── PROGRESS.md             # Tiến độ và bước tiếp theo của phiên làm việc
├── venv/, bin/, output/    # Tự tạo khi cài/chạy (không đưa lên Git)
└── config.json, cookies.txt, .env   # Cấu hình cục bộ (không đưa lên Git)
```

Chi tiết quy tắc code: [AGENTS.md](AGENTS.md) và [CLAUDE.md](CLAUDE.md). Lịch sử thay đổi: [CHANGELOG.md](CHANGELOG.md).

### Chạy test

Test viết bằng `unittest`:

```bat
venv\Scripts\python.exe -m unittest discover -s tests -t .
```

Chạy riêng một nhóm, ví dụ phần dịch:

```bat
venv\Scripts\python.exe -m unittest tests.test_translator tests.test_translator_split
```

## Credits

- **Whisper**: OpenAI
- **yt-dlp**: yt-dlp team
- **FFmpeg**: FFmpeg team
- **HDemucs**: Meta AI (qua TorchAudio)
- **VoiceStudio / OmniVoice**: lồng tiếng cục bộ

## License

MIT License

## Phiên bản

Bản hiện tại: **v2.6** (PySide6). Lịch sử thay đổi: [CHANGELOG.md](CHANGELOG.md).

Bản web (React + FastAPI) nằm ở nhánh `web-v3`, chưa hoàn thiện.
