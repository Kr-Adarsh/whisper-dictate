# Changelog

## TinyASR integration

- Added the pinned upstream TinyASR library through Python's built-in ctypes.
- Added `ASR_BACKEND` and `ASR_OUTPUT_MODE` switches; retained Faster-Whisper.
- Keep the selected model loaded between shortcut-controlled microphone sessions.
- Added streaming recognition with finalized insertion or experimental guarded GTK live revisions.
- Added a non-focusing live preview for VS Code/browser fields and unavailable accessibility, with the effective output mode reported by `--status`.
- Added guarded inline revisions for Chromium/Electron text fields on X11, with clipboard-free keystrokes, individually checked corrections, automatic accessibility activation, and preview fallback when unsupported.
- Bind the live text field at the first words and ignore unchanged partials, avoiding premature stops during silent startup or launch-time focus changes.
- Handle Chromium's non-breaking spaces and empty-editor placeholder during inline verification, preventing false shutdowns after phrase commits or full draft revisions.
- Read the active paragraph in structured Chromium editors such as VS Code's Codex input, instead of comparing typed words with paragraph-object markers on the enclosing field.
- Keep unchanged suffixes during corrections and combine pending recognition updates before typing, retaining commits while skipping obsolete partial drafts.
- Let confirmed editing progress renew the helper timeout, preventing long corrections from being killed midway through deletion; verify focus between bounded insertion chunks.
- Show TinyASR's live preview in `final` mode while inserting only committed phrases.
- Release the inline edit guard after a fully committed phrase, allowing manual edits between phrases and rebinding at the next spoken words.
- Use preview and finalized insertion for VS Code's native editor input, preventing verification shutdowns after the first words.
- Keep matching text inside large revisions and retry brief accessibility inconsistencies before stopping, while retaining focus and manual-edit checks.
- Replace the large preview with a compact three-line overlay, translucent where supported, with an idle indicator and a draggable, remembered X11 position.
- Moved runtime code into `dictation/`, with separate backend adapters and a short CLI entry point.
- Added project-local setup, lightweight TinyASR requirements, and lifecycle/output/native checks.

## 2.0.0

- **Faster-Whisper**: Replaced vanilla openai-whisper with faster-whisper (CTranslate2, int8 on CPU, float16 on GPU). Now transcribes directly from memory with no temporary `.wav` files on disk.
- **Silero VAD**: Added Silero VAD to detect natural speech pauses (`PAUSE_THRESHOLD_SECONDS=0.65`) instead of fixed 4.5s hard slicing. Words are no longer cut in half.
- **Flush on Exit**: Added a flush routine so whatever you were saying right before pressing ESC (or stopping) gets transcribed and typed instead of being dropped.
- **Single-Shortcut Toggle**: You can now map one shortcut to start dictation and press the same shortcut again to stop.
- **Config & .env**: Added `config.py` that parses `.env` / env vars / CLI flags with default fallback to system settings.
- **Indian Dialect & Context Support**: Prompt priming for natural conversational English, punctuation, and dialect vocabulary.
- **X11 Text Injection**: Cleaner typing with `xdotool --clearmodifiers` (plus optional clipboard paste mode) and auto-detection for Wayland.
- **Audio Feedback**: Subtle start/stop chime.
