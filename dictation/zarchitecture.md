# How dictation fits together

The shortcut talks to a local background process. That process owns the loaded model and creates a recording session when needed. Both backends use the same microphone, output and desktop helpers.

## Where to change things

| File | Handles |
| --- | --- |
| `backends/tinyasr.py` | Native TinyASR binding, streaming events and language validation |
| `backends/whisper/__init__.py` | Faster-Whisper loading, decoding and recording sessions |
| `backends/whisper/vad.py` | Whisper's Silero speech segmentation |
| `backends/whisper/text.py` | Whisper's text filtering and phrase continuation |
| `session.py` | Microphone capture, recognition/output workers and shutdown |
| `service.py` | Resident model, local socket and shortcut commands |
| `output.py` | Transcript snapshots, inline/preview selection and recovery |
| `accessibility.py` | Verified inline corrections through AT-SPI |
| `injector.py` | Finalized typing through X11/Wayland tools |
| `preview.py` | Floating preview, sizing, dragging and idle state |
| `../config.py` | `.env` settings and CLI arguments |
| `../scripts/setup_tinyasr.py` | TinyASR downloads and native build |

Whisper-only processing stays under `backends/whisper/`. TinyASR has its own speech detection, punctuation and context; it does not use Whisper's prompt, VAD thresholds or text filters. Backend imports are lazy, so TinyASR doesn't need PyTorch or Faster-Whisper installed.

## Recording lifecycle

`whisper_dictate.sh` runs the project venv's Python, from the project directory. Without a venv, it uses `python3` from the current environment.

The service loads one backend and listens on `.local/run/control.sock`. The shortcut toggles recording; `--start` and `--stop` are explicit alternatives. `--quit` also unloads the model. `--no-toggle` runs one foreground recording. Add the launcher with `--serve` to desktop startup if you want the model preloaded at login.

Audio is 16 kHz mono, delivered in 40 ms chunks. A recognition worker consumes the four-second audio queue; an output worker handles text separately. Pending updates are combined before insertion, keeping every committed phrase and the newest partial. Stopping drains audio, finishes recognition and inserts pending finalized text before closing the mic session. Audio and transcript text aren't saved by the service.

A failed microphone or typing backend stops the session and reports its error. `--status` shows the effective output mode and last session error; startup and fallback details go to `.local/run/service.log`.

## Output modes

`final` shows TinyASR's evolving words in the preview and inserts only committed phrases. Whisper always uses finalized insertion without a streaming preview. TinyASR's sentence completion can still wait through a short hesitation; it doesn't commit at every pause.

`live` attempts inline revisions when the first words arrive. Supported GTK fields use native editable-text operations. Supported Chromium/Electron fields on X11 use keystrokes. Corrections retain matching text at the ends and inside the revised range, changing only what differs.

Before each deletion and insertion chunk, the helper checks focus, caret, selection and text. It never selects text or uses clipboard paste for inline edits. Verification allows up to 300 ms for accessibility updates. Confirmed progress renews the helper's three-second inactivity timeout, so a long correction isn't killed just for taking time.

Once a phrase is fully committed with no unfinished words, its guard is released. You can type manually or move the cursor during the pause; the next phrase binds at the current cursor. Structured Chromium fields such as Codex chat use their active paragraph, while focus and selection checks stay on the enclosing field. Placeholder decorations are excluded from offsets.

### Preview fallback

VS Code's native file editor (`native-edit-context`) and xterm.js terminal inputs use preview/finalized typing before any inline insertion. Their helper input doesn't reliably represent the document or terminal command line. Unsupported fields, embedded objects, ambiguous focus and unavailable accessibility also use this path.

If an inline correction fails, the helper closes and recording continues through preview/finalized insertion. The unverified phrase may already be partly inserted, so it is left untouched and never replayed. New phrases resume insertion at the current cursor. Fallback stays active for the rest of that recording; start a fresh recording in a supported field to try inline again.

If the preview itself fails, finalized insertion continues without it. Accessibility checks and keystrokes aren't an atomic editor transaction; the verification guards remain necessary even when an app appears to work.

### Unicode and clipboard

Chromium inline keystrokes currently support ASCII. Unsupported characters end inline editing before that correction. GTK native insertion supports Unicode. Chromium fields containing supplementary characters such as emoji use preview because their accessible offsets are unreliable in testing. Finalized Unicode typing still depends on the selected input tool; system-wide Devanagari insertion hasn't been validated.

`TYPING_METHOD=type` preserves the clipboard. Explicitly choosing `paste` uses `xclip` and Ctrl+V, changing the clipboard. No fallback silently switches to paste.

### Preview window

The preview follows the latest one to three lines and shrinks to “Listening…” after two seconds without changed text. It doesn't take keyboard focus. Drag its dotted handle to move it.

`PREVIEW_OPACITY` controls the speaking surface, from `0` (transparent) to `1` (opaque); the idle indicator stays unchanged. Without desktop compositing, the surface is opaque. On X11, the default position is lower-left and dragged positions are saved in `.local/run/preview-position.json`. Native Wayland placement and position restoration depend on the compositor.

## Models and settings

`whisp_lang` belongs to Whisper (`en`, `hi`, `auto`, etc.); `tiny_lang` belongs to TinyASR. `--language` overrides the selected backend's setting. The old shared `LANGUAGE` variable is no longer read.

`TINYASR_THREADS` sets CPU workers for parallel model operations. More workers aren't always faster and don't change recognition results. `TINYASR_BEAM` sets full-context search width: `1` is greedy/fastest; `4` considers more alternatives at extra CPU cost. Initial streaming text is always greedy.

TinyASR's default model pack is `en-ru-uk`. To use Hindi:

```bash
.venv/bin/python scripts/setup_tinyasr.py --model-pack hi-mr-ur
```

```dotenv
tiny_lang=hi
TINYASR_MODEL=.local/tinyasr/models/hi-mr-ur.tzf
```

Restart the service after changing model settings. Available packs are listed when setup receives an unknown `--model-pack`. Path overrides are `TINYASR_LIBRARY`, `TINYASR_MODEL` and `TINYASR_VAD`.

Upstream auto-detection uses a separate TinyLID model. It isn't wired into this utility yet; `tiny_lang=auto` is rejected. Automatic model downloads, language switching and transcript replay are future work.

Setup uses the upstream revision and file hashes in `scripts/tinyasr.lock.json`, then builds C API version 10 for Python's `ctypes`. Models, source and build files stay in `.local/tinyasr/`; an optional local Rust toolchain stays in `.local/cargo/` and `.local/rustup/`. No download is needed during normal use. Upstream licensing is retained in `.local/tinyasr/source/LICENSE`.

`requirements-tinyasr.txt` contains the shared lightweight Python dependencies. `requirements.txt` adds Faster-Whisper and PyTorch. `./install.sh` (or `--tinyasr`) installs TinyASR only and builds the native backend; `./install.sh --whisper` and `./install.sh --whisper-cuda` install Faster-Whisper without TinyASR. Both backends can share the same `.venv`, selected by `ASR_BACKEND` in `.env`.

## Desktop setup

GTK/AT-SPI helpers run under `/usr/bin/python3`, outside the venv. On Ubuntu their packages are `python3-gi`, `gir1.2-gtk-3.0` and `gir1.2-atspi-2.0`. The preview can work without accessibility; missing GTK support falls back to finalized typing.

X11 typing uses `xdotool`. Wayland needs a working `wtype` or `ydotool` setup; compositor support varies, and native Wayland behavior hasn't been validated here. Global ESC detection uses `pynput`; if the desktop restricts it, stop with the shortcut or `--stop`.

For VS Code versions that don't expose editable fields, fully quit VS Code after saving work and relaunch with `code --force-renderer-accessibility /path/to/whisper-dictate`. Some setups also need `editor.accessibilitySupport` set to `on`.

## Checks

```bash
.venv/bin/python -B -m unittest discover -s tests -v
```

Tests are grouped by component under `tests/`. They don't open the microphone or type into desktop apps. TinyASR native tests require the built library/model; synthetic English speech also uses `espeak-ng` and `tiny_lang=en`. Whisper unit tests use fake decoder responses. Installer tests use fake commands; they don't install packages. Service tests bind a temporary local Unix socket.

### Comparing recognition latency

Use the same speech recording for both backends, with the models already installed:

```bash
HF_HUB_OFFLINE=1 .venv/bin/python -B scripts/benchmark_asr.py your-recording.ogg --backend tinyasr --reference your-transcript.txt --report pvt/tinyasr-results.json
HF_HUB_OFFLINE=1 .venv/bin/python -B scripts/benchmark_asr.py your-recording.ogg --backend whisper --reference your-transcript.txt --report pvt/whisper-results.json
```

Each command warms recognition, then replays the audio three times at 1x through a four-second queue. Reports include settings, audio hashes, transcripts and timed recognition events. An overflowing queue marks the run as failed; failed runs are excluded from timing medians and accuracy scores. `--reference` is optional; adjusted word error rates ignore punctuation, case, `uh`/`um`, cut-off word fragments and consecutive repeated words. Contractions and spelling variants can still count as errors.

The README's first streamed text is the earliest nonempty draft or committed phrase; its last finalized phrase is the last nonempty commit event. Both are timed from the recording's start, including its opening silence. Whisper streams committed phrases; TinyASR also emits drafts. Stop drain measures remaining recognition and flush time after the last audio chunk; it doesn't measure sentence-end detection. These are recognition timings, excluding model loading, microphone hardware and desktop insertion. One recording isn't a general speed or accuracy benchmark. Keep recordings and reports private; the script doesn't open the microphone or type into apps.

The README figures use a 46.33s decoded natural speech sample with pauses and faster speech, English on both backends, Whisper `small` CPU int8 and TinyASR's `en-ru-uk` pack with four threads/beam four. Three retained runs per backend completed. An earlier Whisper attempt overflowed the queue; its full timings weren't saved. The retained Whisper transcripts also omitted spoken phrases, so these numbers describe responsiveness, not equivalent transcription quality. Private recordings and detailed reports aren't included in the repo.
