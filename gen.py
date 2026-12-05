E = "- [ ] E. Xuất/nhập bản dịch + sửa UI + không gộp câu"
H1_new = "- [ ] F. Lỗi tab Chỉnh lồng tiếng hiện video cũ (video 1) khi đã xử lý video 2"
BLANK = ""
TEST = "## Test end-to-end cuối cùng (chỉ làm sau khi A,B,C,D đều DONE)"
PH = "**Phiên code tiếp: không còn việc code nào của E. Việc đầu tiên là chủ repo kiểm tra trên Windows (dưới đây); sau đó mới làm Phần D trên nhánh riêng `chore/cleanup-dead-ui`.**"

F = [
"### F. Lỗi tab Chỉnh lồng tiếng hiện video cũ (2026-12-05) — ĐANG ĐIỀU TRA, CHƯA SỬA CODE",
"Triệu chứng (chủ repo báo): nhập link 1, xử lý bình thường, tab Chỉnh lồng tiếng bình thường. Dán link 2, xử lý bình thường, nhưng qua tab Chỉnh lồng tiếng thì HÌNH là video 1, còn phụ đề + tiếng đúng video 2.",
"- [x] F0. Chủ repo xác nhận: bấm Xử lý link 2 TẢI ĐÚNG video mới nhất → giả thuyết ban đầu (`ytdlp_wrapper.py::download` dùng lại `output/_temp/raw_video.mp4` cũ) đã bị LOẠI, không sửa theo hướng đó.",
"- [ ] F1. Nguyên nhân còn lại nằm ở tab Chỉnh lồng tiếng (phụ đề + tiếng đã đúng, chỉ khung hình sai). Cần điều tra: `src/timeline/playback.py::SyncPlaybackEngine.load_media` / `_on_media_status` / `_prime_preview_frame` (đổi `QMediaPlayer.setSource` sang file mới khi player đã primed/pause có thể giữ khung hình cũ), `src/views/timeline_editor.py::load_path` (`initial_video`) và `_on_media_ready` (nạp proxy), `VideoPreviewWidget._on_video_frame`. Việc đầu: thêm log đường dẫn `self.video`, proxy và `playback.current_source` mỗi lần nạp để biết đường dẫn đúng mà hình cũ, hay đường dẫn sai. Cần hỏi chủ repo: khi gặp lỗi, đã bấm nút \"Tải\" hay chỉ đổi tab?",
"- [ ] F2. Lỗi phụ đã thấy trong code (độc lập): `qt_app.py::_switch_page` chỉ gọi `timeline_editor.load()` khi `timeline_editor.project is None` → xử lý video mới xong, tab KHÔNG tự tải timeline mới. Hướng sửa: `TimelineEditor` nhớ thư mục đã tải, tải lại khi `last_render_dir` đổi (lưu bản chưa lưu trước khi nạp mới); logic quyết định tách khỏi Qt để unit test.",
"- [ ] F3. Test (unit + chạy thật 2 video liên tiếp trên Windows), commit riêng từng phần, message ghi \"[F1]\" / \"[F2]\".",
"- Commit(s) liên quan: (chưa có)",
]
P = [
"**ƯU TIÊN (2026-12-05): Phần F. Chưa sửa dòng code nào. Giả thuyết tải nhầm video cũ đã bị loại (F0). Làm tiếp: plan thêm log chẩn đoán cho F1 (`playback.py::load_media`, `timeline_editor.py::load_path`/`_on_media_ready`) → chủ repo chạy 2 video liên tiếp và gửi log → mới sửa. F2 (`qt_app.py::_switch_page`) làm sau. Chỉ làm trên nhánh `feature/ai-translate-timeline-rework`. Phần D chờ sau F.**",
]

def hunk(old_start, new_start, before, after, ins):
    old = [before, after]
    new = [before] + ins + [after]
    s = f"@@ -{old_start},{len(old)} +{new_start},{len(new)} @@\n"
    s += " " + before + "\n"
    for l in ins: s += "+" + l + "\n"
    s += " " + after + "\n"
    return s

ins2 = F + [BLANK]
ins3 = P + [BLANK]
body  = hunk(19, 19, E, BLANK, [H1_new])
body += hunk(67, 67 + 1, BLANK, TEST, ins2)
body += hunk(76, 76 + 1 + len(ins2), BLANK, PH, ins3)
hdr = """From 0000000000000000000000000000000000000000 Mon Sep 17 00:00:00 2001
From: Claude <noreply@anthropic.com>
Date: Sat, 5 Dec 2026 12:00:00 +0700
Subject: [PATCH] [F] PROGRESS.md: ghi dieu tra loi tab Chinh long tieng hien video cu

Chua sua code. Loai gia thuyet tai nhầm raw_video.mp4 cu; ghi cac huong
dieu tra tiep theo (playback.load_media, timeline_editor.load_path, _switch_page).
---
 PROGRESS.md | 1 +
 1 file changed

diff --git a/PROGRESS.md b/PROGRESS.md
--- a/PROGRESS.md
+++ b/PROGRESS.md
"""
open("/mnt/user-data/outputs/0001-PROGRESS-phan-F.patch","w",encoding="utf-8").write(hdr+body+"-- \n2.45.0\n\n")

# test on fake file with the same anchor lines at the same positions
lines = [f"filler {i}" for i in range(1,100)]
lines[18]=E; lines[19]=BLANK; lines[66]=BLANK; lines[67]=TEST; lines[75]=BLANK; lines[76]=PH
open("PROGRESS.md","w",encoding="utf-8").write("\n".join(lines)+"\n")
