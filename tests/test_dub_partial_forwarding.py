"""U6b: ``process_video`` / ``step7_dub`` chuyển ``partial_cb`` xuống lúc tạo giọng (FFmpeg thật, giả TTS)."""
import json
import unittest
from pathlib import Path
from unittest import mock

from src.modules import workflow
from tests.test_dub_flow_cover_at_export import DubFlowTests


class PartialForwardingTests(DubFlowTests):
    def test_process_video_reports_partial_timeline_while_dubbing(self):
        seen = []

        def cb(path, done, total):
            data = json.loads(Path(path).read_text(encoding="utf-8"))  # file đã ghi xong lúc được báo
            seen.append((Path(path).name, done, total, len(data["tracks"][0]["clips"]), len(data["subtitles"])))

        with mock.patch.dict("os.environ", {"AI_TRANSLATION_ENABLED": "false"}):
            self.process(self.state(), enable_dub=True, partial_cb=cb)
        self.assertEqual(seen, [("dub_timeline.partial.json", 1, 2, 1, 2)])
        self.assertFalse((self.out / "dub_timeline.partial.json").exists())  # xong thì bản dở bị xóa
        self.assertTrue((self.out / "dub_timeline.json").exists())

    def test_run_without_callback_behaves_as_before(self):
        with mock.patch.dict("os.environ", {"AI_TRANSLATION_ENABLED": "false"}):
            self.process(self.state(), enable_dub=True)
        self.assertTrue((self.out / "dub_timeline.json").exists())

    def test_step7_dub_forwards_the_callback(self):
        callback = object()
        with mock.patch.object(workflow, "render_dubbed_outputs", return_value={"dub_track": Path("a.wav")}) as render:
            workflow.step7_dub("v.mp4", [{"start": 0, "end": 1, "text": "x."}], "out", partial_cb=callback)
        self.assertIs(render.call_args.kwargs["partial_cb"], callback)


# Chỉ lấy phần dựng sẵn của DubFlowTests, không chạy lại các test của nó ở đây.
for _name in [n for n in vars(DubFlowTests) if n.startswith("test_")]:
    setattr(PartialForwardingTests, _name, None)
del DubFlowTests

if __name__ == "__main__":
    unittest.main()
