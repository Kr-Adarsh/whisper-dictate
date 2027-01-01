import os
import math
import sys
import argparse
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent


def load_dotenv(dotenv_path=PROJECT_DIR / ".env"):
    if not os.path.exists(dotenv_path):
        return
    try:
        with open(dotenv_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, val = line.split("=", 1)
                    key = key.strip()
                    val = val.split("#", 1)[0].strip().strip("'\"")
                    if key:
                        os.environ[key] = val
    except Exception:
        pass


load_dotenv()


class Config:
    def __init__(self):
        # Shared recording and output settings.
        self.asr_backend = os.environ.get("ASR_BACKEND", "whisper").lower()
        self.output_mode = os.environ.get("ASR_OUTPUT_MODE", "final").lower()
        self.sample_rate = 16000
        self.audio_device = os.environ.get("AUDIO_DEVICE")
        self.preview_opacity = max(0.0, min(1.0, float(os.environ.get("PREVIEW_OPACITY", "0.94"))))
        self.typing_backend = os.environ.get("TYPING_BACKEND", "auto")
        self.typing_delay_ms = int(os.environ.get("TYPING_DELAY_MS", "1"))
        self.typing_method = os.environ.get("TYPING_METHOD", "type")
        self.sound_alerts = os.environ.get("SOUND_ALERTS", "true").lower() in ("true", "1", "yes")
        self.toggle_mode = os.environ.get("TOGGLE_MODE", "true").lower() in ("true", "1", "yes")

        # TinyASR.
        self.tiny_lang = os.environ.get("tiny_lang", "en")
        tiny_dir = PROJECT_DIR / ".local" / "tinyasr"
        self.tinyasr_library = Path(os.environ.get("TINYASR_LIBRARY", str(tiny_dir / "libtinyasr.so"))).expanduser()
        self.tinyasr_model = Path(os.environ.get("TINYASR_MODEL", str(tiny_dir / "models" / "en-ru-uk.tzf"))).expanduser()
        self.tinyasr_vad = Path(os.environ.get("TINYASR_VAD", str(tiny_dir / "models" / "silero_vad.onnx"))).expanduser()
        self.tinyasr_threads = int(os.environ.get("TINYASR_THREADS", "2"))
        self.tinyasr_beam = int(os.environ.get("TINYASR_BEAM", "4"))
        self.tinyasr_pause_seconds = float(os.environ.get("TINYASR_PAUSE_SECONDS", "0.7"))

        # Faster-Whisper.
        self.whisp_lang = os.environ.get("whisp_lang", "en")
        default_model = "small.en" if self.whisp_lang == "en" else "small"
        self.model_name = os.environ.get("WHISPER_MODEL", default_model)
        self.device = os.environ.get("DEVICE", "auto")
        self.compute_type = os.environ.get("COMPUTE_TYPE", "auto")
        self.vad_threshold = float(os.environ.get("VAD_THRESHOLD", "0.35"))
        self.pause_threshold = float(os.environ.get("PAUSE_THRESHOLD_SECONDS", "0.7"))
        self.min_speech_duration = float(os.environ.get("MIN_SPEECH_DURATION", "0.2"))
        self.max_speech_duration = float(os.environ.get("MAX_SPEECH_DURATION", "8.0"))
        self.pre_roll_duration = float(os.environ.get("PRE_ROLL_SECONDS", "0.3"))
        self.post_roll_duration = float(os.environ.get("POST_ROLL_SECONDS", "0.3"))
        self.initial_prompt = os.environ.get(
            "INITIAL_PROMPT",
            "Hello, this is standard conversational English, including Indian Diallect, Accent of English terms and natural punctuation."
        )
        self.language = self.tiny_lang if self.asr_backend == "tinyasr" else self.whisp_lang

    def parse_cli_args(self):
        parser = argparse.ArgumentParser(description="Whisper Dictate")
        parser.add_argument("--model", "-m", type=str, default=None, help=f"Whisper model (default: {self.model_name})")
        parser.add_argument("--language", "-l", type=str, default=None, help="Language for the selected backend; TinyASR requires a loaded-pack language, Whisper also supports auto")
        parser.add_argument("--device", "-d", type=str, default=None, help=f"Device: auto, cuda, cpu (default: {self.device})")
        parser.add_argument("--list-devices", action="store_true", help="List audio input devices")
        parser.add_argument("--no-alerts", action="store_true", help="Disable start/stop sound alerts")
        parser.add_argument("--no-toggle", action="store_true", help="Disable single-instance toggle")
        parser.add_argument("--backend", choices=("whisper", "tinyasr"), help="Recognition backend")
        parser.add_argument("--output-mode", choices=("final", "live"), help="Preview with finalized insertion, or revisable inline text")
        parser.add_argument("--serve", action="store_true", help="Keep the model ready in the foreground, microphone off")
        parser.add_argument("--start", action="store_true", help="Start recording if idle")
        parser.add_argument("--stop", action="store_true", help="Stop recording and finish pending text")
        parser.add_argument("--status", action="store_true", help="Show background process status")
        parser.add_argument("--doctor", action="store_true", help="Check display, typing tools, helpers and dependencies")
        parser.add_argument("--quit", action="store_true", help="Stop recording and unload the background process")
        parser.add_argument("--stdout", action="store_true", help="Print recognition events instead of inserting text (foreground only)")

        args = parser.parse_args()

        if args.list_devices:
            import sounddevice as sd
            print("\n=== Audio Input Devices ===")
            devices = sd.query_devices()
            default_input = sd.default.device[0]
            for idx, dev in enumerate(devices):
                if dev['max_input_channels'] > 0:
                    prefix = " * " if idx == default_input else "   "
                    print(f"{prefix}[{idx}] {dev['name']}")
            print(" * = Default device\n")
            sys.exit(0)

        if args.model:
            self.model_name = args.model
        if args.device:
            self.device = args.device
        if args.no_alerts:
            self.sound_alerts = False
        if args.no_toggle:
            self.toggle_mode = False

        if args.backend:
            self.asr_backend = args.backend
        self.language = args.language or (self.tiny_lang if self.asr_backend == "tinyasr" else self.whisp_lang)
        if args.output_mode:
            self.output_mode = args.output_mode
        if self.asr_backend not in ("whisper", "tinyasr"):
            parser.error("ASR_BACKEND must be whisper or tinyasr")
        if self.output_mode not in ("final", "live"):
            parser.error("ASR_OUTPUT_MODE must be final or live")
        if self.tinyasr_threads < 1 or self.tinyasr_beam < 1:
            parser.error("TINYASR_THREADS and TINYASR_BEAM must be positive")
        if not math.isfinite(self.tinyasr_pause_seconds) or (self.tinyasr_pause_seconds != 0 and self.tinyasr_pause_seconds < 0.48):
            parser.error("TINYASR_PAUSE_SECONDS must be 0 (native timing) or at least 0.48")
        if sum((args.start, args.stop, args.status, args.doctor, args.quit, args.serve)) > 1:
            parser.error("Choose only one of --start, --stop, --status, --doctor, --quit, --serve")
        if args.stdout and not (args.serve or args.no_toggle):
            parser.error("--stdout requires --serve or --no-toggle")
        self.args = args

        return self


config = Config()
