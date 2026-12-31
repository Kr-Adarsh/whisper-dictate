import time
import queue
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from scripts.benchmark_asr import replay, word_error_rate


class BenchmarkTests(unittest.TestCase):
    def test_word_errors_count_edits_and_keep_disfluency_policy_explicit(self):
        self.assertEqual(word_error_rate("One two three.", "one four five six")["errors"], 3)
        self.assertEqual(word_error_rate("I'm, uh, spea- speaking.", "I'm speaking")["errors"], 2)
        self.assertEqual(word_error_rate("I'm, uh, spea- speaking.", "I'm speaking", True)["errors"], 0)
        self.assertEqual(word_error_rate("I'm, I'm speaking in, uh, in English.", "I'm speaking in English", True)["errors"], 0)
        with self.assertRaises(ValueError):
            word_error_rate("", "Hello")

    def test_replay_waits_for_audio_and_drains_pending_chunks(self):
        received = []
        closed = []

        def push(chunk):
            received.append(chunk.copy())
            time.sleep(0.06)
            return [{"type": "partial", "text": "Hello"}]

        session = SimpleNamespace(push=push, finish=lambda: [{"type": "commit", "text": "Hello world."}],
                                  close=lambda: closed.append(True))
        audio = np.arange(3 * 640, dtype=np.float32)
        result = replay(SimpleNamespace(new_session=lambda: session), audio)
        np.testing.assert_array_equal(np.concatenate(received), audio)
        self.assertGreaterEqual(result["first_partial_s"], 0.10)
        self.assertGreater(result["stop_drain_s"], 0)
        self.assertGreaterEqual(result["first_commit_s"], 0.22)
        self.assertEqual(result["transcript"], "Hello world.")
        self.assertEqual(result["unfinished_text"], "")
        self.assertFalse(result["events"][0]["on_stop"])
        self.assertTrue(result["events"][-1]["on_stop"])
        self.assertEqual(closed, [True])

    def test_recognition_error_fails_run_and_closes_session(self):
        closed = []

        def fail(chunk):
            raise RuntimeError("decoder failed")

        session = SimpleNamespace(push=fail, finish=lambda: [], close=lambda: closed.append(True))
        result = replay(SimpleNamespace(new_session=lambda: session), np.zeros(1600, dtype=np.float32))
        self.assertEqual(result["error"], "decoder failed")
        self.assertEqual(closed, [True])

    def test_silence_does_not_report_empty_events_as_first_text(self):
        session = SimpleNamespace(push=lambda chunk: [{"type": "partial", "text": " "}],
                                  finish=lambda: [{"type": "commit", "text": ""}], close=lambda: None)
        result = replay(SimpleNamespace(new_session=lambda: session), np.zeros(640, dtype=np.float32))
        self.assertIsNone(result["first_partial_s"])
        self.assertIsNone(result["first_commit_s"])
        self.assertEqual(result["transcript"], "")

    def test_overflow_is_reported_instead_of_slowing_audio_delivery(self):
        def push(chunk):
            time.sleep(0.2)
            return []

        session = SimpleNamespace(push=push, finish=lambda: [], close=lambda: None)
        small_queue = queue.Queue(maxsize=2)
        with patch("scripts.benchmark_asr.queue.Queue", return_value=small_queue):
            result = replay(SimpleNamespace(new_session=lambda: session), np.zeros(6400, dtype=np.float32))
        self.assertIn("queue overflowed", result["error"])
        self.assertLess(result["delivered_audio_s"], 0.4)
        self.assertEqual(result["max_queued_audio_s"], 0.08)
