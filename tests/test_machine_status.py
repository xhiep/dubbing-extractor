import subprocess
import unittest

from src.components.machine_status import GpuSampler, collect_machine_status, query_nvidia_smi


class _Memory:
    percent = 47


class _Psutil:
    def cpu_percent(self):
        return 23

    def virtual_memory(self):
        return _Memory()


class _Cuda:
    def is_available(self):
        return True

    def get_device_name(self, _index):
        return "NVIDIA GeForce RTX 5060"

    def memory_reserved(self, _index):
        return 512 * 1024 * 1024

    def get_device_properties(self, _index):
        return type("Properties", (), {"total_memory": 8 * 1024 * 1024 * 1024})()


class _Torch:
    cuda = _Cuda()


class MachineStatusTests(unittest.TestCase):
    def test_collects_cpu_ram_and_cuda_values(self):
        status = collect_machine_status(_Psutil(), _Torch())

        self.assertEqual(status["cpu"], "CPU 23%")
        self.assertEqual(status["ram"], "RAM 47%")
        self.assertEqual(status["gpu"], "GPU RTX 5060")
        self.assertEqual(status["vram"], "VRAM 512/8192 MB")

    def test_system_wide_gpu_info_wins_over_process_only_torch_numbers(self):
        info = {"name": "RTX 5060", "used_mb": 4211.0, "total_mb": 8151.0, "load": 37.0}
        status = collect_machine_status(_Psutil(), _Torch(), info)

        self.assertEqual(status["gpu"], "GPU RTX 5060 37%")
        self.assertEqual(status["vram"], "VRAM 4211/8151 MB")


def _smi(stdout, returncode=0):
    return lambda *args, **kwargs: subprocess.CompletedProcess(args, returncode, stdout, "")


class NvidiaSmiTests(unittest.TestCase):
    def test_parses_first_gpu(self):
        info = query_nvidia_smi(_smi("NVIDIA GeForce RTX 5060, 4211, 8151, 37\n"))
        self.assertEqual(info, {"name": "RTX 5060", "used_mb": 4211.0, "total_mb": 8151.0, "load": 37.0})

    def test_load_not_available(self):
        self.assertIsNone(query_nvidia_smi(_smi("RTX, 1, 2, [N/A]"))["load"])

    def test_failures_return_none(self):
        def missing(*_args, **_kwargs):
            raise FileNotFoundError("nvidia-smi")

        def slow(*_args, **_kwargs):
            raise subprocess.TimeoutExpired("nvidia-smi", 5)

        for run in (missing, slow, _smi("", 9), _smi(""), _smi("garbage")):
            self.assertIsNone(query_nvidia_smi(run))

    def test_sampler_stores_latest_value(self):
        sampler = GpuSampler(query=lambda: {"name": "x"})
        sampler.refresh()
        sampler.wait()
        self.assertEqual(sampler.latest, {"name": "x"})


if __name__ == "__main__":
    unittest.main()
