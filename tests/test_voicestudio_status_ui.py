"""Nút trạng thái VoiceStudio (Qt offscreen, không mở tiến trình thật)."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.modules.tts import voicestudio_launcher as launcher
from src.views import voicestudio_status as view


class StatusButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.state = launcher.OFFLINE
        self.config = {"voicestudio_autostart": False}
        patches = [
            patch.object(view, "load_app_config", side_effect=lambda: dict(self.config)),
            patch.object(launcher, "server_state", side_effect=lambda *_: self.state),
            patch.object(launcher, "find_running_executable", return_value=None),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.button = view.VoiceStudioStatusButton(poll_ms=3_600_000)
        self.addCleanup(self.button.deleteLater)
        self.online, self.messages = [], []
        self.button.online.connect(lambda: self.online.append(1))
        self.button.message.connect(self.messages.append)

    def settle(self):
        """Hỏi trạng thái xong rồi vẽ lại."""
        self.button._poll_thread.join(5)
        self.button.tick()
        self.button._poll_thread.join(5)
        self.button.tick()

    def test_shows_state_and_signals_once_when_online(self):
        self.settle()
        self.assertIn("Chưa chạy", self.button.text())
        self.state = launcher.ONLINE
        self.settle()
        self.settle()
        self.assertIn("Đang chạy", self.button.text())
        self.assertEqual(len(self.online), 1)

    def test_offline_with_autostart_reads_as_resting_not_crashed(self):
        self.config = {"voicestudio_autostart": True}
        self.settle()
        self.assertIn("Đang nghỉ", self.button.text())
        self.assertNotIn("Chưa chạy", self.button.text())

    def test_learns_path_of_running_app_and_saves_it(self):
        self.state = launcher.ONLINE
        with patch.object(launcher, "find_voicestudio_executable", return_value=None), \
                patch.object(launcher, "find_running_executable", return_value=Path("D:/vs/VoiceStudio.exe")), \
                patch.object(view, "save_app_config") as save:
            self.button._path_learned = False
            self.settle()
            self.settle()
        save.assert_called_with({"voicestudio_path": str(Path("D:/vs/VoiceStudio.exe"))})

    def test_click_offline_starts_and_reports_failure(self):
        self.settle()
        with patch.object(launcher, "find_voicestudio_executable", return_value=Path("vs.exe")), \
                patch.object(launcher, "ensure_voicestudio", side_effect=RuntimeError("hong")) as ensure:
            self.button.click()
            self.button._start_thread.join(5)
        self.settle()
        ensure.assert_called_once()
        self.assertIn("[ERROR] hong", self.messages)
        self.assertEqual(self.button.toolTip(), "hong")

    def test_click_without_executable_asks_user_and_cancel_does_nothing(self):
        self.settle()
        with patch.object(launcher, "find_voicestudio_executable", return_value=None), \
                patch.object(view.QFileDialog, "getOpenFileName", return_value=("", "")) as dialog, \
                patch.object(launcher, "ensure_voicestudio") as ensure:
            self.button.click()
        dialog.assert_called_once()
        ensure.assert_not_called()

    def test_click_when_online_reloads_voices_without_launching(self):
        self.state = launcher.ONLINE
        self.settle()
        with patch.object(launcher, "ensure_voicestudio") as ensure:
            self.button.click()
        ensure.assert_not_called()
        self.assertEqual(len(self.online), 2)


if __name__ == "__main__":
    unittest.main()
