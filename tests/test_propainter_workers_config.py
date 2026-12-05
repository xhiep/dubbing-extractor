import unittest
from unittest import mock

from src.utils.logo_removal import resolve_propainter_workers


class WorkersConfigTests(unittest.TestCase):
    def test_default_invalid_and_clamped(self):
        self.assertEqual(resolve_propainter_workers(None), 2)
        self.assertEqual(resolve_propainter_workers("abc"), 2)
        self.assertEqual(resolve_propainter_workers(3), 3)
        self.assertEqual(resolve_propainter_workers("3"), 3)
        self.assertEqual(resolve_propainter_workers(0), 1)
        self.assertEqual(resolve_propainter_workers(-5), 1)
        self.assertEqual(resolve_propainter_workers(99), 4)

    def test_step4_passes_workers_from_config_to_runner(self):
        from src.modules import workflow
        seen = {}

        class FakeRunner:
            def __init__(self, directory, **kw):
                seen.update(kw)

        with mock.patch("src.modules.video_processing.propainter_runner.ProPainterRunner", FakeRunner), \
                mock.patch("src.modules.workflow.load_app_config", return_value={"propainter_workers": 3}):
            self.assertEqual(workflow._propainter_workers_from_config(), 3)
            runner = workflow._make_propainter_runner(None, None)
        self.assertEqual(seen.get("workers"), 3)
        self.assertIsInstance(runner, FakeRunner)


if __name__ == "__main__":
    unittest.main()
