"""Thin ctypes binding to the pinned upstream TinyASR C API (version 10)."""
import ctypes as C
import json


def words_text(words):
    text = ""
    for word in words:
        if text and not word.get("join", False):
            text += " "
        text += word["text"]
    return text


class TinyASRBackend:
    supports_live = True

    def __init__(self, config):
        self.config = config
        self.model = None
        for path in (config.tinyasr_library, config.tinyasr_model, config.tinyasr_vad):
            if not path.is_file():
                raise RuntimeError(f"Missing TinyASR file: {path}. Run: python3 scripts/setup_tinyasr.py --install-rust")
        self.lib = C.CDLL(str(config.tinyasr_library.resolve()))
        if not hasattr(self.lib, "tinyasr_session_set_pause"):
            raise RuntimeError("Rebuild TinyASR with: python3 scripts/setup_tinyasr.py --install-rust")
        signatures = {
            "tinyasr_version": (C.c_uint32, []),
            "tinyasr_load_file": (C.c_void_p, [C.c_char_p, C.c_char_p, C.c_void_p, C.c_size_t]),
            "tinyasr_set_threads": (None, [C.c_void_p, C.c_uint32]),
            "tinyasr_free": (None, [C.c_void_p]),
            "tinyasr_lang_count": (C.c_uint32, [C.c_void_p]),
            "tinyasr_lang": (C.c_char_p, [C.c_void_p, C.c_uint32]),
            "tinyasr_session_new": (C.c_void_p, [C.c_void_p, C.c_char_p, C.c_void_p, C.c_uint32, C.c_int, C.c_void_p, C.c_size_t]),
            "tinyasr_session_push": (C.c_char_p, [C.c_void_p, C.POINTER(C.c_float), C.c_size_t]),
            "tinyasr_session_set_pause": (None, [C.c_void_p, C.c_float]),
            "tinyasr_session_finish": (C.c_char_p, [C.c_void_p]),
            "tinyasr_session_free": (None, [C.c_void_p]),
        }
        for name, (restype, argtypes) in signatures.items():
            function = getattr(self.lib, name)
            function.restype, function.argtypes = restype, argtypes
        version = self.lib.tinyasr_version()
        if version != 10:
            raise RuntimeError(f"TinyASR API {version} is unsupported; rebuild using scripts/setup_tinyasr.py")
        error = C.create_string_buffer(1024)
        self.model = self.lib.tinyasr_load_file(str(config.tinyasr_model).encode(), str(config.tinyasr_vad).encode(), error, len(error))
        if not self.model:
            raise RuntimeError(error.value.decode("utf-8", "replace"))
        try:
            self.languages = [self.lib.tinyasr_lang(self.model, i).decode() for i in range(self.lib.tinyasr_lang_count(self.model))]
            if config.language == "auto":
                raise RuntimeError("TinyASR needs an explicit tiny_lang, e.g. en. Automatic identification is not enabled.")
            if config.language.lower() not in [lang.lower() for lang in self.languages]:
                raise RuntimeError(f"Language {config.language!r} is unavailable in this pack: {', '.join(self.languages)}")
            self.lib.tinyasr_set_threads(self.model, config.tinyasr_threads)
        except Exception:
            self.close()
            raise

    def new_session(self):
        return TinyASRSession(self)

    def close(self):
        if self.model:
            self.lib.tinyasr_free(self.model)
            self.model = None


class TinyASRSession:
    def __init__(self, backend):
        self.backend = backend
        self.session = None
        error = C.create_string_buffer(1024)
        self.session = backend.lib.tinyasr_session_new(backend.model, backend.config.language.encode(), None, backend.config.tinyasr_beam, 0, error, len(error))
        if not self.session:
            raise RuntimeError(error.value.decode("utf-8", "replace"))
        backend.lib.tinyasr_session_set_pause(self.session, backend.config.tinyasr_pause_seconds)

    @staticmethod
    def events(raw):
        result = []
        for event in json.loads(raw or b"[]"):
            kind = event["type"]
            if kind == "commit":
                result.append({"type": kind, "text": words_text(event["words"])})
            elif kind == "partial":
                result.append({"type": kind, "text": words_text(event["open"] + event["tail"])})
            elif kind == "pause":
                result.append({"type": "boundary", "text": ""})
            elif kind == "replace":
                # tinypar is deliberately not loaded: it can rewrite finalized text.
                raise RuntimeError("Unexpected replacement of committed TinyASR text")
        return result

    def push(self, audio):
        import numpy as np
        pcm = np.ascontiguousarray(audio, dtype=np.float32).reshape(-1)
        return self.events(self.backend.lib.tinyasr_session_push(self.session, pcm.ctypes.data_as(C.POINTER(C.c_float)), pcm.size))

    def finish(self):
        if not self.session:
            return []
        return self.events(self.backend.lib.tinyasr_session_finish(self.session))

    def close(self):
        if self.session:
            self.backend.lib.tinyasr_session_free(self.session)
            self.session = None
