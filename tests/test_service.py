import multiprocessing
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dictation import service


def fake_service(loads, starts, stops):
    class Backend:
        def close(self): pass

    def load(_):
        loads.value += 1
        return Backend()

    class Session:
        output_mode = "final"
        error = None
        def __init__(self, *args): pass
        def start(self): starts.value += 1
        def stop(self): stops.value += 1

    config = SimpleNamespace(asr_backend="tinyasr", model_name="small", language="en", device="auto", output_mode="final")
    with patch("dictation.backends.load_backend", load), patch("dictation.session.RecordingSession", Session):
        service.serve(config)


class ServiceTests(unittest.TestCase):
    def test_repeated_toggles_keep_one_loaded_model(self):
        context = multiprocessing.get_context("fork")
        loads, starts, stops = (context.Value("i", 0) for _ in range(3))
        with tempfile.TemporaryDirectory(prefix="dictate-test-") as temp:
            root = Path(temp)
            with patch.object(service, "RUNTIME", root), patch.object(service, "SOCKET", root / "control.sock"):
                process = context.Process(target=fake_service, args=(loads, starts, stops))
                process.start()
                try:
                    deadline = time.monotonic() + 5
                    while not service.SOCKET.exists():
                        if not process.is_alive() or time.monotonic() > deadline:
                            self.fail("Test service failed to start")
                        time.sleep(0.02)
                    self.assertEqual(service.request("status")["state"], "ready")
                    for _ in range(3):
                        self.assertEqual(service.request("toggle")["state"], "recording")
                        self.assertEqual(service.request("toggle")["state"], "ready")
                    self.assertEqual((loads.value, starts.value, stops.value), (1, 3, 3))
                    self.assertFalse(service.request("start", {"backend": "whisper"})["ok"])
                    self.assertEqual(service.request("start", {"output_mode": "live"})["state"], "recording")
                    service.request("quit")
                    process.join(5)
                    self.assertEqual(process.exitcode, 0)
                    self.assertEqual(stops.value, 4)
                    self.assertFalse(service.SOCKET.exists())
                finally:
                    if process.is_alive():
                        process.terminate()
                        process.join(5)
                        if process.is_alive(): process.kill(); process.join()


if __name__ == "__main__":
    unittest.main()
