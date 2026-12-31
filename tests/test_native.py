import copy
import shutil
import unittest

from config import config
from dictation.backends.tinyasr import TinyASRBackend


@unittest.skipUnless(config.tinyasr_library.is_file() and config.tinyasr_model.is_file(), "Run scripts/setup_tinyasr.py for native tests")
class NativeTests(unittest.TestCase):
    def test_silence_and_fresh_sessions(self):
        import numpy as np
        backend = TinyASRBackend(config)
        try:
            for _ in range(2):
                session = backend.new_session()
                try:
                    events = session.push(np.zeros(16000, dtype=np.float32)) + session.finish()
                    self.assertFalse([e for e in events if e["type"] == "commit" and e["text"]])
                finally:
                    session.close()
        finally:
            backend.close()

    def test_explicit_language_required(self):
        settings = copy.copy(config)
        settings.language = "auto"
        with self.assertRaisesRegex(RuntimeError, "explicit LANGUAGE"):
            TinyASRBackend(settings)

    @unittest.skipUnless(shutil.which("espeak-ng"), "espeak-ng is optional for synthetic speech testing")
    def test_speech_emits_partials_and_commits(self):
        import io
        import subprocess
        import wave
        import numpy as np
        raw = subprocess.run(["espeak-ng", "--stdout", "-s", "145", "Hello world. This is a test of live voice dictation."], check=True, capture_output=True).stdout
        with wave.open(io.BytesIO(raw)) as wav:
            rate = wav.getframerate()
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768
        pcm = np.interp(np.arange(int(len(pcm) * 16000 / rate)) * rate / 16000, np.arange(len(pcm)), pcm).astype(np.float32)
        backend = TinyASRBackend(config)
        session = backend.new_session()
        try:
            events = []
            for start in range(0, len(pcm), 640):
                events.extend(session.push(pcm[start:start + 640]))
            events.extend(session.finish())
            self.assertTrue(any(e["type"] == "partial" and e["text"] for e in events))
            text = " ".join(e["text"] for e in events if e["type"] == "commit").lower()
            self.assertIn("hello", text)
            self.assertIn("dictation", text)
        finally:
            session.close()
            backend.close()


if __name__ == "__main__":
    unittest.main()
