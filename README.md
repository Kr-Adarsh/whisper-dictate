# Whisper Dictate (Linux)

Offline, system-wide dictation. Press your shortcut, speak into the focused text field, and press it again or ESC to stop. The selected model stays loaded between recordings; the microphone closes when dictation stops.

Choose TinyASR for streaming recognition or Faster-Whisper for the original phrase-based pipeline. Audio stays in memory. Normal TinyASR use needs no network after setup.

[![Demo GIF](whisper_demo.GIF)](https://www.youtube.com/watch?v=5lCzA79Nh_I?si=n5zIrvNtfmzjpADw)

## Setup

Linux, Python 3.9+, and a microphone are required. The existing `.venv` is reused.

```bash
./install.sh --tinyasr  # Lightweight Python dependencies + local native build
./install.sh           # Original CPU Whisper setup
./install.sh --cuda    # Original CUDA Whisper setup
```

For an already installed project, add TinyASR with:

```bash
.venv/bin/python scripts/setup_tinyasr.py --install-rust
```

This downloads only the pinned upstream Rust sources, the English/Russian/Ukrainian pack, and Silero VAD. Files are verified against the pinned Git blob hashes. The C API is built as a shared library for Python's built-in `ctypes`; no unofficial Python binding is required. If Cargo is missing, `--install-rust` installs a toolchain inside `.local/`, without changing your shell or system Rust. A compiler/linker is required (`build-essential` on Ubuntu, included by `install.sh`).

Sources, build output, and models live in ignored `.local/`. The model files stay on disk; the background process keeps the selected model in RAM. Rebooting or quitting unloads RAM, but does not require downloading again. TinyASR and its models retain the upstream Apache-2.0 license in `.local/tinyasr/source/LICENSE`.

## Daily use

Keep your desktop shortcut pointed at the same launcher:

```bash
/path/to/whisper-dictate/whisper_dictate.sh
```

The first invocation starts the background process and recording. Further invocations toggle recording. Stopping finishes pending text and leaves the model ready.

```bash
./whisper_dictate.sh --status  # Ready or recording, backend and output mode
./whisper_dictate.sh --start   # Start if idle
./whisper_dictate.sh --stop    # Finish recording, keep model loaded
./whisper_dictate.sh --quit    # Finish recording and unload the process
./whisper_dictate.sh --serve   # Keep model ready in a terminal; mic initially off
./whisper_dictate.sh --no-toggle  # One foreground recording, exit when stopped
./whisper_dictate.sh --list-devices
```

To preload at login, add the absolute launcher path followed by `--serve` to your desktop's Startup Applications. ESC is handled by `pynput`; on desktops that restrict global keyboard events, use the shortcut or `--stop`.

Stop any instance of the old application before the first run of this version. Runtime socket/lock files and startup errors live in `.local/run/`; inspect `service.log` if startup fails. Dictated text and audio are not saved by the background process.

## Compare output modes

Set the defaults in `.env`:

```dotenv
ASR_BACKEND=tinyasr
ASR_OUTPUT_MODE=live
LANGUAGE=en
TINYASR_THREADS=2
TINYASR_BEAM=4
WHISPER_MODEL=small
```

Or choose a mode when starting the next recording:

```bash
./whisper_dictate.sh --output-mode live
# Stop with ESC or the shortcut, then try:
./whisper_dictate.sh --output-mode final
```

`final` shows TinyASR's evolving words in a small preview and inserts only committed phrases using your existing X11/Wayland typing backend. TinyASR processes audio while you speak, so it does not wait for the old VAD to produce a complete phrase before beginning recognition. Sentence completion still takes time; committed text is not guaranteed to appear at every short hesitation. Whisper retains finalized insertion without a streaming preview.

`live` shows tentative words while you speak, allowing later corrections without changing recognition settings. Supported GTK fields use native text edits. Supported Chromium/Electron fields on X11 use keystrokes to replace the changed range, retaining unchanged words on either side. The helper checks text, focus, caret, and selection before each deletion and insertion chunk and verifies the result before proceeding. It never selects text or uses clipboard paste, preserving both the regular clipboard and Linux's middle-click selection buffer.

Pending recognition updates are combined before typing, keeping every committed phrase and the latest partial instead of replaying obsolete drafts. Long corrections report confirmed progress so they are not cut off by a fixed total timeout; a helper that stops responding still fails safely.

Corrections retain matching text inside the revised range as well as at its ends. Each separate change is verified before proceeding. Accessibility reads may briefly lag behind an edit; verification retries for up to 300 ms without sending further keys, and still stops if text, focus, caret, or selection do not match.

Structured Chromium inputs such as VS Code's Codex chat use the active paragraph's text and caret, while focus and selection remain checked on the enclosing field. Placeholder decorations are excluded from text offsets. Editors without a single accessible active paragraph, or containing unsupported embedded objects, use the preview fallback before insertion.

VS Code's native file editor uses an EditContext input whose accessible text does not reliably reflect the document. It uses the live preview and finalized insertion, selected before any inline typing. Chat fields with verifiable text retain inline revisions.

The live text field is chosen when the first words arrive, allowing focus to settle after launching from a shortcut or terminal. Empty, unchanged results do not run edit checks. The helper requests Chromium's accessibility tree automatically. If a VS Code version still exposes only its window/frame, save your work, fully quit VS Code, then launch it with `code --force-renderer-accessibility /path/to/whisper-dictate`. Some Linux setups also need VS Code's `editor.accessibilitySupport` setting set to `on`.

Chromium keystroke insertion currently supports ASCII dictation. If recognition produces an unsupported character, inline dictation stops before that correction rather than dropping characters. GTK native insertion supports Unicode. Chromium fields containing supplementary Unicode characters such as emoji use the preview fallback because their accessibility offsets are unreliable in testing.

When inline updates are unavailable, a small preview window shows the evolving transcript while finalized phrases enter the focused input box. The preview does not take keyboard focus and closes when recording stops.

The preview fits one to three lines and shrinks to a listening indicator after two seconds without changed text. Its dark background is translucent when compositing is available, with an opaque fallback for readability. Drag the dotted handle to move it. On X11, the position is remembered in `.local/run/preview-position.json`; the default is the lower-left corner. Native Wayland placement and position restoration depend on the compositor, so absolute placement is only applied on X11.

`PREVIEW_OPACITY=0.94` controls the speaking preview's black surface: lower values are more transparent, `1` is opaque. It leaves the listening indicator unchanged. Changes apply on the next dictation start, without reloading the model. Without desktop compositing, the preview uses a solid black surface.

Inline revisions preserve text outside the dictated range. Once a phrase is fully committed with no unfinished words, its edit guard is released. You can edit manually during the pause; the next spoken words bind to the current field and cursor without rewriting earlier phrases. Editing manually or moving focus/cursor while a draft is still being revised stops inline recording. Accessibility checks and simulated input are not an atomic editor transaction, so inline mode remains experimental. Each backspace is individually checked; corrections do not use an unchecked repeated-backspace command. Finalized insertion still uses the configured `TYPING_METHOD` (`type` by default; explicitly choosing `paste` changes the clipboard).

`--status` reports the effective mode: `live` for inline revisions, `live-preview` for the floating preview, or `final` if neither is available. The last effective mode remains visible after stopping. Startup/fallback reasons are recorded in `.local/run/service.log`.

On Ubuntu, the preview uses system packages `python3-gi` and `gir1.2-gtk-3.0`; inline revisions also use `gir1.2-atspi-2.0`. Helpers run under `/usr/bin/python3`, outside the project venv. If a GUI preview cannot start, finalized insertion remains available. The preview does not require a working accessibility bus.

For a recognition-only test that prints events without typing into another app:

```bash
./whisper_dictate.sh --quit
./whisper_dictate.sh --no-toggle --stdout --output-mode live
```

Compare responsiveness, final words, punctuation, and correction behavior using the same spoken passages. Synthetic speech tests verify the adapter, not accuracy on your accent. Whisper supports finalized output; requesting live mode with Whisper uses finalized output.

## Switching backends

Changing the output mode takes effect on the next recording. Changing the backend, model, language, thread count, or other model settings requires restarting the background process:

```bash
./whisper_dictate.sh --quit
./whisper_dictate.sh --backend whisper --output-mode final
```

For a permanent switch, set `ASR_BACKEND=whisper` in `.env`. Whisper retains CPU/CUDA selection, prompt context, confidence filters, and the existing Silero pre/post-roll behavior. `WHISPER_MODEL`, `DEVICE`, `COMPUTE_TYPE`, `INITIAL_PROMPT`, and the old VAD thresholds apply to Whisper. TinyASR uses its own speech detection, punctuation, and streaming context; it does not interpret Whisper prompts or confidence thresholds.

TinyASR requires an explicit supported language. Automatic language identification is not included in this integration. To use another language pack, run setup with `--model-pack NAME`, then set `LANGUAGE` and `TINYASR_MODEL` in `.env`. Available pack names are listed if setup receives an unknown name. Optional path overrides: `TINYASR_LIBRARY`, `TINYASR_MODEL`, and `TINYASR_VAD`.

## Where things live

```text
whisper_dictate.py              CLI entry point
whisper_dictate.sh              Shortcut launcher; activates .venv
config.py                      .env settings and CLI arguments
injector.py                    Existing finalized X11/Wayland insertion
vad.py                         Existing Whisper Silero segmentation

dictation/
  service.py                   Background lifetime and shortcut commands
  session.py                   Microphone, recognition worker, output worker
  output.py                    Partial/committed text and output-mode selection
  accessibility.py             Guarded live edits through system AT-SPI
  preview.py                   Non-focusing live transcript window
  text.py                      Existing Whisper text validation/formatting
  backends/
    tinyasr.py                 Upstream C API binding and streaming events
    whisper.py                 Original Faster-Whisper decoding

scripts/
  setup_tinyasr.py              One-time native build and model setup
  tinyasr.lock.json             Upstream revision and file integrity hashes

tests/                         Output, lifecycle and optional native smoke tests
.local/                        Ignored models, toolchain, build and runtime files
```

## Checks

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Tests do not open the microphone or type into desktop apps. Native tests are skipped until TinyASR is built; synthetic speech testing additionally uses `espeak-ng` when available. Service tests need permission to bind a local Unix socket.

*~Kr-Adarsh*
