import copy
import shutil
import unittest

from config import config
from dictation.backends.tinyasr import TinyASRBackend, TinyASRSession, words_text


class TinyASREventTests(unittest.TestCase):
    def test_native_event_normalization(self):
        self.assertEqual(words_text([{"text": "你"}, {"text": "好", "join": True}]), "你好")
        events = TinyASRSession.events(b'[{"type":"eou","at":1},{"type":"partial","open":[{"text":"Hello"}],"tail":[{"text":"world"}]}]')
        self.assertEqual(events, [{"type": "partial", "text": "Hello world"}])

    def test_pause_preserves_commit_and_next_draft_order(self):
        self.assertEqual(TinyASRSession.events(b'[{"type":"commit","words":[{"text":"First."}]},{"type":"pause"},{"type":"partial","open":[],"tail":[{"text":"Next"}]}]'),
                         [{"type": "commit", "text": "First."}, {"type": "boundary", "text": ""}, {"type": "partial", "text": "Next"}])


@unittest.skipUnless(config.tinyasr_library.is_file() and config.tinyasr_model.is_file(), "Run scripts/setup_tinyasr.py for native tests")
class TinyASRNativeTests(unittest.TestCase):
    def setUp(self):
        self.config = copy.copy(config)
        self.config.language = config.tiny_lang

    def test_silence_and_fresh_sessions(self):
        import numpy as np
        backend = TinyASRBackend(self.config)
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
        settings = copy.copy(self.config)
        settings.language = "auto"
        with self.assertRaisesRegex(RuntimeError, "explicit tiny_lang"):
            TinyASRBackend(settings)

    @unittest.skipUnless(shutil.which("espeak-ng") and config.tiny_lang == "en", "English synthetic speech testing uses espeak-ng and tiny_lang=en")
    def test_speech_emits_partials_and_commits(self):
        pcm = self.speech("Hello world. This is a test of live voice dictation.")
        backend = TinyASRBackend(self.config)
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

    @staticmethod
    def speech(text):
        import io
        import subprocess
        import wave
        import numpy as np
        raw = subprocess.run(["espeak-ng", "--stdout", "-s", "145", text], check=True, capture_output=True).stdout
        with wave.open(io.BytesIO(raw)) as wav:
            rate = wav.getframerate()
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768
        return np.interp(np.arange(int(len(pcm) * 16000 / rate)) * rate / 16000, np.arange(len(pcm)), pcm).astype(np.float32)

    @unittest.skipUnless(shutil.which("espeak-ng") and config.tiny_lang == "en", "English pause testing uses espeak-ng")
    def test_pause_commits_and_resumes_in_the_same_native_session(self):
        import numpy as np
        self.config.tinyasr_pause_seconds = 0.7
        backend = TinyASRBackend(self.config)
        session = backend.new_session()
        pointer = session.session
        try:
            for phrase, expected in (("Hello world. This is a test of live voice dictation.", "hello"),
                                     ("This is another test of live voice dictation after a pause.", "another")):
                with self.subTest(phrase=phrase):
                    pcm = np.concatenate([self.speech(phrase), np.zeros(24000, dtype=np.float32)])
                    events = []
                    for start in range(0, len(pcm), 640):
                        events.extend(session.push(pcm[start:start + 640]))
                    boundary = next(i for i, event in enumerate(events) if event["type"] == "boundary")
                    text = " ".join(event["text"] for event in events[:boundary] if event["type"] == "commit").lower()
                    self.assertIn(expected, text)
                    self.assertEqual(session.session, pointer)
        finally:
            session.close()
            backend.close()


if __name__ == "__main__":
    unittest.main()
