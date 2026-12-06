"""U1: video tải về phải được giữ trong output riêng của nó, không nằm lại ở `_temp` dùng chung.

Lỗi gốc: `output/_temp/raw_video.mp4` là một đường dẫn cố định. Video 1 dừng ở điểm
duyệt bản dịch, xử lý link 2 ghi/xoá đúng file đó, rồi tiếp tục video 1 thì hình là video 2.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.modules import workflow
from src.utils.render_preview import ORIGINAL_STEM, keep_original_video


class Step1KeepsDownloadedVideoTests(unittest.TestCase):
    URL1 = "https://example.test/video-1"
    URL2 = "https://example.test/video-2"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.output = self.root / "output"
        self.payloads = {self.URL1: b"V1", self.URL2: b"V2"}
        self.titles = {self.URL1: "video mot", self.URL2: "video hai"}
        self.downloads = []

    def _fake_download(self, url, temp_dir, log_cb=None):
        # Giống yt-dlp: luôn ghi đúng một đường dẫn cố định trong thư mục tạm dùng chung.
        temp_dir = Path(temp_dir)
        video = temp_dir / "raw_video.mp4"
        audio = temp_dir / "audio_goc.mp3"
        video.write_bytes(self.payloads[url])
        audio.write_bytes(b"audio-" + self.payloads[url])
        self.downloads.append(url)
        return video, audio, self.titles[url]

    def _step1(self, source):
        config_get = lambda key, default=None: str(self.output) if key == "output_base_dir" else default
        with patch.object(workflow.config, "get", side_effect=config_get), \
             patch.object(workflow, "download", side_effect=self._fake_download):
            return workflow.step1_prepare(source)

    def test_downloaded_video_stays_with_its_own_output_after_another_link_is_processed(self):
        first = self._step1(self.URL1)
        second = self._step1(self.URL2)   # ghi đè đúng đường dẫn tạm mà video 1 từng dùng

        for result, expected in ((first, b"V1"), (second, b"V2")):
            video = Path(result["raw_video"])
            self.assertEqual(video.parent, Path(result["out_dir"]))
            self.assertEqual(video.stem, ORIGINAL_STEM)
            self.assertEqual(video.read_bytes(), expected)

    def test_shared_temp_dir_no_longer_holds_the_downloaded_video(self):
        result = self._step1(self.URL1)
        self.assertFalse((Path(result["temp_dir"]) / "raw_video.mp4").exists())

    def test_step4_keep_original_video_reuses_the_moved_file(self):
        result = self._step1(self.URL1)
        out_dir = Path(result["out_dir"])
        kept = keep_original_video(Path(result["raw_video"]), out_dir)
        self.assertEqual(kept, Path(result["raw_video"]))
        self.assertEqual(len(list(out_dir.glob(f"{ORIGINAL_STEM}.*"))), 1)
        self.assertEqual(kept.read_bytes(), b"V1")

    def test_stale_original_with_another_extension_is_replaced_not_left_beside_it(self):
        # Xử lý lại cùng tiêu đề trong cùng một phút -> cùng thư mục output, còn video_goc.* cũ.
        out_dir = self.output / "video_mot_20261205_1200"
        out_dir.mkdir(parents=True)
        (out_dir / f"{ORIGINAL_STEM}.mkv").write_bytes(b"OLD")
        fixed_now = patch.object(workflow, "datetime")
        with fixed_now as fake_datetime:
            fake_datetime.now.return_value.strftime.return_value = "20261205_1200"
            result = self._step1(self.URL1)

        self.assertEqual(Path(result["out_dir"]), out_dir)
        originals = sorted(path.name for path in out_dir.glob(f"{ORIGINAL_STEM}.*"))
        self.assertEqual(originals, [f"{ORIGINAL_STEM}.mp4"])
        self.assertEqual(Path(result["raw_video"]).read_bytes(), b"V1")

    def test_local_file_keeps_its_own_path_and_is_not_moved(self):
        source = self.root / "bai_cua_toi.mp4"
        source.write_bytes(b"LOCAL")
        audio = self.root / "extracted.mp3"
        audio.write_bytes(b"audio")
        config_get = lambda key, default=None: str(self.output) if key == "output_base_dir" else default
        with patch.object(workflow.config, "get", side_effect=config_get), \
             patch.object(workflow, "extract_audio_local", return_value=audio):
            result = workflow.step1_prepare(str(source))
        self.assertEqual(result["raw_video"], str(source))
        self.assertEqual(source.read_bytes(), b"LOCAL")


if __name__ == "__main__":
    unittest.main()
