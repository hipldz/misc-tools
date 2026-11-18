import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from dashboard.services.git import run_git
from tests.helpers import cleanup_fixture


class FetchCancellationTests(unittest.TestCase):
    def test_cancel_terminates_a_running_process(self):
        temporary = tempfile.mkdtemp(prefix="gfd-cancel-")
        original_popen = subprocess.Popen
        processes, result = [], []
        started = threading.Event()
        cancel = threading.Event()

        def spawn(command, **kwargs):
            if command[0] != "git":
                return original_popen(command, **kwargs)
            process = original_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
            processes.append(process)
            started.set()
            return process

        worker = threading.Thread(target=lambda: result.append(run_git(temporary, ["fetch"], cancel=cancel)))
        try:
            with patch("dashboard.services.git.subprocess.Popen", side_effect=spawn):
                worker.start()
                self.assertTrue(started.wait(3))
                cancel.set()
                worker.join(3)
                self.assertFalse(worker.is_alive())
            self.assertTrue(result[0]["cancelled"])
            self.assertIsNotNone(processes[0].poll())
        finally:
            cancel.set()
            for process in processes:
                if process.poll() is None:
                    process.kill()
            worker.join(5)
            cleanup_fixture(temporary)
