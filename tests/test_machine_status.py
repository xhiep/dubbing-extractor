import unittest

from src.components.machine_status import collect_machine_status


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


if __name__ == "__main__":
    unittest.main()
