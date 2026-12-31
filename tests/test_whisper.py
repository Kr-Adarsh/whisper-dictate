import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from config import Config
from dictation.backends.whisper import WhisperBackend, WhisperSession


def segment(text, **overrides):
    return SimpleNamespace(text=text, **{
        "compression_ratio": 1.0, "no_speech_prob": 0.1, "avg_logprob": -0.1, **overrides
    })


class WhisperTests(unittest.TestCase):
    def session(self, language="en", model="small"):
        backend = SimpleNamespace(
            config=SimpleNamespace(language=language, model_name=model, initial_prompt="Initial context"),
            model=Mock(), vad=Mock()
        )
        return WhisperSession(backend)

    def test_filters_unreliable_segments_and_preserves_continuation(self):
        session = self.session()
        session.backend.model.transcribe.side_effect = [
            ([segment("Hello"), segment("noise", no_speech_prob=0.9),
              segment("repeat", compression_ratio=3), segment("uncertain", avg_logprob=-2), segment("!!!")], None),
            ([segment("World.")], None)
        ]
        self.assertEqual(session.transcribe("first audio"), [{"type": "commit", "text": "Hello"}])
        self.assertEqual(session.transcribe("next audio"), [{"type": "commit", "text": "world."}])
        self.assertEqual(session.backend.model.transcribe.call_args.kwargs["initial_prompt"], "Hello")

    def test_language_is_passed_to_the_decoder(self):
        for language, model, expected in (("en", "small", "en"), ("hi", "small", "hi"),
                                          ("auto", "small", None), ("en", "small.en", None)):
            with self.subTest(language=language, model=model):
                session = self.session(language, model)
                session.backend.model.transcribe.return_value = ([], None)
                self.assertEqual(session.transcribe("audio"), [])
                self.assertEqual(session.backend.model.transcribe.call_args.kwargs["language"], expected)

    def test_segments_and_flush_emit_all_finalized_phrases(self):
        session = self.session()
        session.backend.vad.process_chunk.return_value = ["first audio", "second audio"]
        session.backend.vad.flush.return_value = ["last audio"]
        session.backend.model.transcribe.side_effect = [([segment(text)], None) for text in ("First.", "Second.", "Last.")]
        events = session.push("microphone chunk") + session.finish()
        self.assertEqual([event["text"] for event in events], ["First.", "Second.", "Last."])
        self.assertTrue(all(event["type"] == "commit" for event in events))

    def test_cuda_load_failure_falls_back_to_cpu(self):
        config = Config()
        config.device, config.compute_type = "auto", "auto"
        decoder = Mock(side_effect=[RuntimeError("CUDA unavailable"), Mock()])
        vad = Mock()
        modules = {
            "torch": SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True)),
            "faster_whisper": SimpleNamespace(WhisperModel=decoder),
            "dictation.backends.whisper.vad": SimpleNamespace(SileroVADProcessor=vad)
        }
        with patch.dict("sys.modules", modules):
            backend = WhisperBackend(config)
        self.assertEqual(decoder.call_args_list, [
            call(config.model_name, device="cuda", compute_type="float16"),
            call(config.model_name, device="cpu", compute_type="int8")
        ])
        self.assertIs(backend.vad, vad.return_value)
