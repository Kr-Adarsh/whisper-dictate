"""Each backend owns a loaded model and creates fresh recording sessions."""


def load_backend(config):
    if config.asr_backend == "tinyasr":
        from .tinyasr import TinyASRBackend
        return TinyASRBackend(config)
    from .whisper import WhisperBackend
    return WhisperBackend(config)
