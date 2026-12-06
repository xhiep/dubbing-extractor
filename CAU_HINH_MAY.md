# Cấu hình máy của chủ repo (để phiên/AI sau tối ưu đúng máy)

Nguồn: ảnh Windows Settings > About do chủ repo gửi 2026-12-06. Yêu cầu của chủ repo: **tối ưu theo cấu hình này để xử lý nhanh nhất và chuẩn nhất.**

| Thành phần | Thông số |
|---|---|
| CPU | Intel Core i5-14600KF, 3.50 GHz (14 nhân / 20 luồng) |
| RAM | 32 GB (31.8 GB dùng được), 3200 MHz |
| GPU | NVIDIA GeForce RTX 5060, **8 GB VRAM** |
| Ổ đĩa | SSD 954 GB (N-1TB) + SSD 477 GB (P3-512) + SSD 477 GB (E130); tổng 1.86 TB, đã dùng 604 GB |
| Bo mạch | BATTLE-AX B760M-PLUS WIFI |
| Hệ điều hành | Windows, 64-bit |

## Số đo thật đã có
- Whisper large trên CUDA: VRAM 7665/8151 MB (log 2026-12-06, video 2h11, ~4300 câu). Rất sát giới hạn.

## Hệ quả khi tối ưu (nhận định của phiên V5, chưa đo thêm)
- Thắt cổ chai là **VRAM 8 GB**, không phải RAM. Whisper, demucs và VoiceStudio (TTS) không được giữ VRAM cùng lúc; giải phóng giữa các bước.
- RAM 32 GB đủ cho tách giọng demucs trên video dài (đỉnh ước ~14 GB), nên V6 (tách theo khối) hạ ưu tiên; máy 16 GB mới nguy hiểm.
- CPU 20 luồng và SSD rộng chỗ: có thể tiền xử lý audio/ffmpeg song song với GPU, cache lớn trên đĩa không phải lo.
- Đổi model/độ chính xác chỉ sau khi đo thật trên máy này, không đoán.
