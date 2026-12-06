"""Tự khởi động VoiceStudio: không mở tiến trình thật, mọi thứ bên ngoài được giả lập."""
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from src.modules.tts import voicestudio_launcher as vs


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class _Child:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def _run(states, *, child=None, found=Path("VoiceStudio.exe"), records=(None,), **kwargs):
    """Chạy ensure_voicestudio với chuỗi trạng thái định sẵn; trả về (số lần mở, log)."""
    states, records = list(states), list(records)
    launched, logs, clock = [], [], _Clock()

    def launch(path):
        launched.append(path)
        return child or _Child()

    vs.ensure_voicestudio(
        log_cb=logs.append,
        state=lambda _base: states.pop(0) if len(states) > 1 else states[0],
        find=lambda _configured: found, launch=launch,
        record=lambda: records.pop(0) if len(records) > 1 else records[0],
        sleep=clock.sleep, clock=clock, **kwargs,
    )
    return len(launched), logs


class EnsureTests(unittest.TestCase):
    def test_already_online_does_not_launch(self):
        self.assertEqual(_run([vs.ONLINE])[0], 0)

    def test_offline_launches_once_and_waits(self):
        count, logs = _run([vs.OFFLINE, vs.OFFLINE, vs.OFFLINE, vs.BUSY, vs.ONLINE])
        self.assertEqual(count, 1)
        self.assertIn("san sang", logs[-1])

    def test_busy_server_is_awaited_not_relaunched(self):
        self.assertEqual(_run([vs.BUSY, vs.BUSY, vs.ONLINE])[0], 0)

    def test_missing_executable(self):
        with self.assertRaises(vs.VoiceStudioNotFound):
            _run([vs.OFFLINE], found=None)

    def test_autostart_off(self):
        with self.assertRaisesRegex(RuntimeError, "tat tu khoi dong"):
            _run([vs.OFFLINE], autostart=False)

    def test_remote_server_is_never_launched(self):
        with self.assertRaisesRegex(RuntimeError, "may khac"):
            _run([vs.OFFLINE], api_base="http://192.168.1.5:3900")

    def test_crashed_child_fails_fast(self):
        with self.assertRaisesRegex(RuntimeError, "ma 3"):
            _run([vs.OFFLINE], child=_Child(3))

    def test_exit_zero_keeps_waiting(self):
        self.assertEqual(_run([vs.OFFLINE, vs.OFFLINE, vs.OFFLINE, vs.ONLINE], child=_Child(0))[0], 1)

    def test_setup_required_from_new_record(self):
        with self.assertRaisesRegex(RuntimeError, "setup_required"):
            _run([vs.OFFLINE], records=(None, {"stage": "setup_required"}))

    def test_stale_failed_record_is_ignored(self):
        old = {"stage": "failed"}
        self.assertEqual(_run([vs.OFFLINE, vs.OFFLINE, vs.OFFLINE, vs.ONLINE], records=(old,))[0], 1)

    def test_already_open_app_with_failed_backend_fails_fast(self):
        with self.assertRaisesRegex(RuntimeError, "setup_required"):
            _run([vs.OFFLINE], child=_Child(0), records=({"stage": "setup_required"},), timeout=30)

    def test_backend_moved_to_another_port_is_reported(self):
        record = {"stage": "ready", "url": "http://127.0.0.1:4900"}
        clock = _Clock()
        with self.assertRaisesRegex(RuntimeError, "4900"):
            vs.ensure_voicestudio(
                state=lambda base: vs.ONLINE if "4900" in base else vs.OFFLINE,
                find=lambda _c: Path("x.exe"), launch=lambda _p: _Child(0),
                record=lambda: record, sleep=clock.sleep, clock=clock, timeout=30,
            )

    def test_timeout_and_lock_released(self):
        with self.assertRaisesRegex(RuntimeError, "khong san sang sau 30s"):
            _run([vs.OFFLINE], timeout=30)
        self.assertFalse(vs.is_starting())


class DiscoveryTests(unittest.TestCase):
    def test_configured_path_then_default_folder(self):
        with tempfile.TemporaryDirectory() as root:
            chosen = Path(root, "my.exe")
            chosen.write_bytes(b"")
            default = Path(root, "Programs", "VoiceStudio", "VoiceStudio.exe")
            default.parent.mkdir(parents=True)
            default.write_bytes(b"")
            env = {"LOCALAPPDATA": root}
            self.assertEqual(vs.find_voicestudio_executable(str(chosen), env, []), chosen)
            self.assertEqual(vs.find_voicestudio_executable(str(Path(root, "gone.exe")), env, []), default)
            self.assertIsNone(vs.find_voicestudio_executable("", {}, []))

    def test_running_process_skips_terminal_command(self):
        def process(name, exe):
            return type("P", (), {"info": {"name": name, "exe": exe}})()

        found = vs.find_running_executable([
            process("voicestudio.exe", r"D:\VS\resources\cli\voicestudio.exe"),
            process("python.exe", r"D:\py\python.exe"),
            process("VoiceStudio.exe", r"D:\VS\VoiceStudio.exe"),
        ])
        self.assertEqual(str(found), r"D:\VS\VoiceStudio.exe")

    def test_environment_drops_project_redirects_only(self):
        with tempfile.TemporaryDirectory() as root:
            outside = os.path.abspath(os.sep + "shared-hf")
            env = {
                "HF_HOME": os.path.join(root, ".cache", "huggingface"),
                "TEMP": os.path.join(root, ".tmp"),
                "TORCH_HOME": outside,
                "VIRTUAL_ENV": os.path.join(root, "venv"),
                "PATH": "x",
            }
            cleaned = vs.clean_environment(env, Path(root), lambda key: "C:/Temp" if key == "TEMP" else None)
        self.assertEqual(cleaned, {"TEMP": "C:/Temp", "TORCH_HOME": outside, "PATH": "x"})

    def test_launch_uses_background_flag(self):
        calls = []
        vs.launch_voicestudio(Path("/opt/vs/VoiceStudio.exe"), popen=lambda cmd, **kw: calls.append((cmd, kw)))
        self.assertEqual(calls[0][0][1], "--voicestudio-background")
        self.assertNotIn("VIRTUAL_ENV", calls[0][1]["env"])


class ServerStateTests(unittest.TestCase):
    """HTTP thật trên cổng ngẫu nhiên."""

    def _serve(self, body):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *_args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server, f"http://127.0.0.1:{server.server_port}"

    def test_online_busy_offline(self):
        for body, expected in (({"status": "ok"}, vs.ONLINE), ({"status": "loading"}, vs.BUSY)):
            server, base = self._serve(body)
            self.assertEqual(vs.server_state(base), expected)
            server.shutdown()
            server.server_close()
        self.assertEqual(vs.server_state(base), vs.OFFLINE)


if __name__ == "__main__":
    unittest.main()
