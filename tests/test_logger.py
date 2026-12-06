"""Tests for application logging routing from src.* modules into output/app.log."""
import logging
import os
import tempfile
import unittest
from pathlib import Path

from src.utils.logger import setup_logging


class LoggerRoutingTests(unittest.TestCase):
    def setUp(self):
        self._old_cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._cleanup)
        os.chdir(self._tmp.name)
        for name in ("dubbing_extractor", "src"):
            log = logging.getLogger(name)
            for handler in list(log.handlers):
                log.removeHandler(handler)
                handler.close()

    def _cleanup(self):
        for name in ("dubbing_extractor", "src"):
            log = logging.getLogger(name)
            for handler in list(log.handlers):
                log.removeHandler(handler)
                handler.close()
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def test_src_module_logger_writes_warnings_to_app_log(self):
        app_logger = setup_logging()
        app_logger.info("Application started")
        mod_logger = logging.getLogger("src.modules.transcription.translator")
        mod_logger.warning("Pass 1 global context failed; continuing without it: test reason")
        for handler in app_logger.handlers:
            handler.flush()

        log_text = Path("output/app.log").read_text(encoding="utf-8")
        self.assertIn("Application started", log_text)
        self.assertIn("Pass 1 global context failed; continuing without it: test reason", log_text)


if __name__ == "__main__":
    unittest.main()
