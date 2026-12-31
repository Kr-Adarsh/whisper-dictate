from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dictation.session import RecordingSession


class Stream:
    def __init__(self, **kwargs): self.closed = False
    def start(self): pass
    def stop(self): pass
    def close(self): self.closed = True


class Recognizer:
    def __init__(self): self.closed = False
    def push(self, audio): return [{"type": "partial", "text": audio}]
    def finish(self): return [{"type": "commit", "text": "last words"}]
    def close(self): self.closed = True


class Output:
    mode = "live"
    def __init__(self, *args): self.events = []; self.closed = False
    def consume(self, events): self.events.extend(events)
    def close(self): self.closed = True


class SessionTests(unittest.TestCase):
    def test_pending_partials_are_combined_without_losing_commits_or_stop(self):
        config = SimpleNamespace()
        backend = SimpleNamespace(supports_live=True)
        session = RecordingSession(backend, config, lambda: None)
        batches = [
            [{"type": "partial", "text": "stale"}],
            [{"type": "commit", "text": "First."}, {"type": "partial", "text": "another stale draft"}],
            [{"type": "commit", "text": "Second."}, {"type": "partial", "text": "latest"}],
        ]
        expected = [event for batch in batches for event in batch]
        for batch in batches:
            session.events.put(batch)
        session.events.put(None)
        output = Output()
        with patch("dictation.session.TextOutput", return_value=output), patch.object(output, "consume", wraps=output.consume) as consume:
            session.write_loop()
            consume.assert_called_once_with(expected)
        self.assertEqual(output.events, expected)
        self.assertTrue(output.closed)

    def test_stop_drains_audio_then_finishes_text_and_closes_everything(self):
        backend = SimpleNamespace(supports_live=True, new_session=Recognizer)
        config = SimpleNamespace(audio_device=None, sample_rate=16000, sound_alerts=False)
        for _ in range(2):
            with self.subTest(session=_):
                output = Output()
                with patch.dict("sys.modules", {"sounddevice": SimpleNamespace(InputStream=Stream), "pynput": None}), patch("dictation.session.TextOutput", return_value=output):
                    session = RecordingSession(backend, config, lambda: None)
                    session.start()
                    stream = session.stream
                    session.audio.put("first")
                    session.audio.put("second")
                    session.stop()
                self.assertEqual(output.events, [{"type": "partial", "text": "first"}, {"type": "partial", "text": "second"}, {"type": "commit", "text": "last words"}])
                self.assertTrue(stream.closed and output.closed and session.recognizer.closed)
                self.assertFalse(session.worker.is_alive() or session.writer.is_alive())

    def test_output_failure_requests_stop_and_does_not_deadlock(self):
        output = Output()
        output.consume = lambda _: (_ for _ in ()).throw(RuntimeError("field changed"))
        stop = []
        backend = SimpleNamespace(supports_live=True, new_session=Recognizer)
        config = SimpleNamespace(audio_device=None, sample_rate=16000, sound_alerts=False)
        with patch.dict("sys.modules", {"sounddevice": SimpleNamespace(InputStream=Stream), "pynput": None}), patch("dictation.session.TextOutput", return_value=output):
            session = RecordingSession(backend, config, lambda: stop.append(True))
            session.start()
            session.audio.put("draft")
            self.assertTrue(session.output_failed.wait(2))
            session.stop()
        self.assertTrue(stop)
        self.assertEqual(session.error, "field changed")


if __name__ == "__main__":
    unittest.main()
