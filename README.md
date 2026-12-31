# Whisper Dictate (Linux)

Offline, fast, simple, system-wide speech-to-text for Linux using Faster-Whisper and Silero VAD.

Press a shortcut, speak, and the text is typed directly into whatever text field you are focused on. Runs fully locally on your machine. No cloud, no API keys, no telemetry.

**Update:** Added the new [tinyASR](https://github.com/dkaraush/tinyasr) for live and faster transcription; Faster-Whisper is still here if you prefer it (ref `.env`). Also added a preview for live transcription as tinyasr improvises the phrases thus finalised text output is diffrent.

[![Demo GIF](whisper_demo.GIF)](https://www.youtube.com/watch?v=5lCzA79Nh_I?si=n5zIrvNtfmzjpADw)

## Before and now

Same 46s voice recording on an i5-12450H CPU, both models already loaded. Median of three real-time replays:

| Backend | First streamed text | Last finalized phrase |
| --- | --- | --- |
| Faster-Whisper `small` (int8) | 11.5s (ttf phrase) | 49.4s |
| TinyASR (4 threads, beam 4) | 1.2s (ttft) | 45.8s |

Whisper streams completed phrases; TinyASR also streams revisable drafts. Both columns are timed from the recording's start; desktop typing adds its own delay. [Test setup and caveats](dictation/zarchitecture.md#comparing-recognition-latency).

## Setup

Linux, Python 3.9+ and a mic. Tested on X11; Wayland typing depends on your compositor and input tools.

Note: it's highly compatible with x11. As for wayland use the same shortcut key again to exit/stop - esc only works for x11..

```bash
git clone https://github.com/Kr-Adarsh/whisper-dictate.git
cd whisper-dictate
./install.sh
```

That installs TinyASR only. For Faster-Whisper, use `./install.sh --whisper` for CPU or `./install.sh --whisper-cuda` for NVIDIA, then set `ASR_BACKEND=whisper` in `.env`. Both backends can share the same `.venv`, and `.env` picks which one runs.

TinyASR's models download during setup and stay in `.local/`. Whisper downloads its model on first use. After that, both work offline.

## Give it a go

Click a text field, then run:

```bash
./whisper_dictate.sh
```

Press ESC or run it again to stop. The model stays loaded between recordings; the mic closes when you stop.

For everyday use, add a custom keyboard shortcut in your desktop settings. Point it at:

```text
/path/to/whisper-dictate/whisper_dictate.sh
```

Pick whatever key feels right. Mine's `Ctrl + Super + G`.

## Config

The controls are in `.env`, grouped by backend:

```dotenv
ASR_BACKEND=tinyasr       # tinyasr or whisper
ASR_OUTPUT_MODE=live      # live or final
tiny_lang=en
whisp_lang=en
WHISPER_MODEL=small
PREVIEW_OPACITY=0.25
```

- **live:** words appear and get corrected inline where supported. Other fields use a small draggable preview and finalized typing.
- **final:** TinyASR shows the preview and types only finalized phrases. Whisper uses its usual phrase-based typing.

Output mode and preview changes apply to the next recording. After changing a model, language or thread count, run `./whisper_dictate.sh --quit` and start again.

TinyASR's default pack supports English, Russian and Ukrainian. Other packs, thread/beam settings and the current limitations are covered in [architecture.md](dictation/zarchitecture.md).

## Handy commands

```bash
./whisper_dictate.sh --status        # Check what's running
./whisper_dictate.sh --list-devices  # Find your mic
./whisper_dictate.sh --serve         # Load the model without recording
./whisper_dictate.sh --quit          # Unload it
./whisper_dictate.sh --doctor        # status
./whisper_dictate.sh --help
```

You can also pass `--backend whisper`, `--output-mode final` or `--language en` when starting a recording. Switching the backend requires quitting the loaded one first.

If nothing is getting typed, check the focused field and `.local/run/service.log`. Desktop packages and inline setup are covered in the [setup notes](dictation/zarchitecture.md#desktop-setup).

## Dev notes

I built this for my own use and kept improving it along the way. All the controls are in `.env`; feel free to edit em and use it how you'd like.. peace.

Code layout, output behavior and test commands live in [dictation/architecture.md](dictation/zarchitecture.md).

*~Kr-Adarsh*
