"""Original Faster-Whisper decoding and Silero phrase segmentation."""
from dictation.text import format_text_continuation, is_valid_speech


class WhisperBackend:
    supports_live = False

    def __init__(self, config):
        import torch
        from faster_whisper import WhisperModel
        from vad import SileroVADProcessor
        self.config = config
        device = ("cuda" if torch.cuda.is_available() else "cpu") if config.device == "auto" else config.device
        compute = ("float16" if device == "cuda" else "int8") if config.compute_type == "auto" else config.compute_type
        print(f"Loading Whisper '{config.model_name}' on {device} ({compute})...", flush=True)
        try:
            self.model = WhisperModel(config.model_name, device=device, compute_type=compute)
        except Exception:
            if device != "cuda":
                raise
            print("Falling back to CPU (int8)...", flush=True)
            self.model = WhisperModel(config.model_name, device="cpu", compute_type="int8")
        self.vad = SileroVADProcessor(threshold=config.vad_threshold, pause_threshold_sec=config.pause_threshold,
            min_speech_sec=config.min_speech_duration, max_speech_sec=config.max_speech_duration,
            pre_roll_sec=config.pre_roll_duration, post_roll_sec=config.post_roll_duration, sample_rate=config.sample_rate)

    def new_session(self):
        self.vad.reset()
        return WhisperSession(self)

    def close(self):
        self.model = None


class WhisperSession:
    def __init__(self, backend):
        self.backend = backend
        self.prompt = backend.config.initial_prompt
        self.previous = ""

    def transcribe(self, audio):
        config = self.backend.config
        lang = None if config.model_name.endswith(".en") or config.language == "auto" else config.language
        segments, _ = self.backend.model.transcribe(audio, language=lang, initial_prompt=self.prompt,
            condition_on_previous_text=False, temperature=0.0, beam_size=1, repetition_penalty=1.1,
            no_repeat_ngram_size=3, compression_ratio_threshold=2.4, no_speech_threshold=0.6,
            log_prob_threshold=-1.0, vad_filter=False)
        texts = [s.text.strip() for s in segments if s.compression_ratio <= 2.4 and s.no_speech_prob <= 0.6
                 and s.avg_logprob >= -1.0 and is_valid_speech(s.text)]
        text = format_text_continuation(" ".join(texts), self.previous, config.language == "en" or config.model_name.endswith(".en"))
        if not text:
            return []
        self.previous = text
        self.prompt = " ".join(text.split()[-15:])
        return [{"type": "commit", "text": text}]

    def push(self, audio):
        return [event for segment in self.backend.vad.process_chunk(audio) for event in self.transcribe(segment)]

    def finish(self):
        return [event for segment in self.backend.vad.flush() for event in self.transcribe(segment)]

    def close(self):
        pass
