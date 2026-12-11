import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from ssh_manager import SSHManager


class ProductionHandoffTest(unittest.TestCase):
    def test_mixed_card_recognizes_both_session_formats(self):
        host_output = """__GPU_UUIDS__
0, GPU-abc
__GPU_PROCS__
GPU-abc, 111, python, 150
GPU-abc, 222, python, 200
GPU-abc, 333, python, 160
__PS__
111 110 owner 01:00 python train.py
110 1 owner 01:00 SCREEN -dmS gpuq-17-legacy.model bash
222 220 owner 00:45 python evaluate.py
220 1 owner 00:45 /bin/bash /tmp/gpuq-job-gpuqv2-18-abcdef123456.sh
333 1 other 00:20 python evaluate.py --data /tmp/gpuq-job-gpuq-17-legacy.model.sh
"""
        manager = SSHManager()
        with patch.object(manager, "execute", return_value=(0, host_output, "")):
            procs = manager.get_gpu_processes(None)[0]
        self.assertEqual(
            [(p["job_id"], p["session"]) for p in procs],
            [(17, "gpuq-17-legacy.model"), (18, "gpuqv2-18-abcdef123456"), (None, "")],
        )

    def test_screen_probe_failure_is_distinct_from_an_empty_host(self):
        manager = SSHManager()
        with patch.object(manager, "execute", return_value=(255, "", "connection lost")):
            with self.assertRaises(RuntimeError):
                manager.screen_exists(None, "gpuq-17-legacy.model")
        with patch.object(manager, "execute", return_value=(1, "No Sockets found in /run/screen/S-user.", "")):
            self.assertFalse(manager.screen_exists(None, "gpuq-17-legacy.model"))
