"""Finalized insertion and guarded revisions of the current live dictation."""
import json
import os
from pathlib import Path
import selectors
import subprocess

from .injector import get_injector


class DesktopHelper:
    def __init__(self, filename, env=None, command="begin"):
        helper = Path(__file__).with_name(filename)
        self.process = subprocess.Popen(["/usr/bin/python3", "-u", "-B", str(helper)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, env=env)
        try:
            self.request({"command": command, "progress": True}, timeout=1.5)
        except Exception:
            self.close()
            raise

    def request(self, request, timeout=3):
        self.process.stdin.write((json.dumps(request) + "\n").encode())
        self.process.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while True:
                if not selector.select(timeout):
                    raise RuntimeError("Desktop helper stopped responding")
                line = self.process.stdout.readline()
                if not line:
                    self.process.wait(timeout=1)
                    detail = self.process.stderr.read().decode("utf-8", "replace").strip()
                    if "accessibility bus" in detail:
                        raise RuntimeError("The desktop accessibility bus is unavailable")
                    raise RuntimeError(detail[-500:] or "Desktop helper exited before responding")
                try:
                    response = json.loads(line)
                except json.JSONDecodeError:
                    raise RuntimeError("Desktop helper returned an invalid response") from None
                if not response.get("progress"):
                    break
        if not response.get("ok"):
            raise RuntimeError(response.get("error", "Accessibility unavailable"))
        return response

    def replace(self, text):
        self.request({"command": "replace", "text": text})

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            stream.close()


class LiveEditor(DesktopHelper):
    def __init__(self):
        super().__init__("accessibility.py")


class LivePreview(DesktopHelper):
    def __init__(self):
        env = os.environ.copy()
        env["NO_AT_BRIDGE"] = "1"
        env["GIO_USE_VFS"] = "local"
        super().__init__("preview.py", env=env)


class InputFocus(DesktopHelper):
    def __init__(self):
        super().__init__("accessibility.py", command="focus")

    def can_type(self):
        return self.request({"command": "focus"})["editable"]


class Transcript:
    """Build one visible snapshot from a batch of partial/commit events."""
    def __init__(self):
        self.committed = ""
        self.partial = ""

    def update(self, events):
        added = []
        for event in events:
            text = event["text"].replace("\r", " ").replace("\n", " ").strip()
            if event["type"] == "commit":
                if text:
                    self.committed += text + " "
                    added.append(text)
                self.partial = ""
            elif event["type"] == "partial":
                self.partial = text
        return self.committed + self.partial, added


class TextOutput:
    def __init__(self, config, supports_live):
        self.config = config
        self.transcript = Transcript()
        self.editor = None
        self.preview = None
        self.injector = None
        self.focus = None
        self.skip_commit = False
        self.live_requested = config.output_mode == "live" and supports_live
        self.mode = "live" if self.live_requested else "final"
        self.pending_live = self.live_requested
        if config.args.stdout:
            return
        if not self.pending_live:
            if supports_live:
                self.open_preview()
            self.injector = get_injector(config.typing_backend, config.typing_delay_ms, config.typing_method)
        print(f"Output mode: {self.mode}", flush=True)

    def open_live(self):
        self.pending_live = False
        try:
            self.editor = LiveEditor()
        except Exception as error:
            self.fallback(error)
        else:
            if self.preview:
                self.preview.close()
                self.preview = None
            self.mode = "live"

    def fallback(self, error):
        print(f"Inline live insertion unavailable: {error}", flush=True)
        if self.editor:
            self.editor.close()
            self.editor = None
        self.pending_live = False
        self.open_preview()
        self.mode = "live-preview" if self.preview else "final"
        config = self.config
        self.injector = get_injector(config.typing_backend, config.typing_delay_ms, config.typing_method)
        print(f"Output mode: {self.mode}", flush=True)

    def open_preview(self):
        if self.preview:
            return
        try:
            self.preview = LivePreview()
        except Exception as error:
            print(f"Live preview unavailable: {error}. Using finalized phrases.", flush=True)

    def consume(self, events):
        start = 0
        for index, event in enumerate(events):
            if event["type"] != "boundary":
                continue
            self.consume_text(events[start:index])
            if self.editor:
                self.editor.close()
                self.editor = None
            self.transcript = Transcript()
            self.skip_commit = False
            self.pending_live = self.live_requested
            start = index + 1
        self.consume_text(events[start:])

    def consume_text(self, events):
        if self.skip_commit:
            for index, event in enumerate(events):
                if event["type"] == "commit":
                    self.skip_commit = False
                    self.transcript = Transcript()
                    events = events[index + 1:]
                    break
        visible, committed = self.transcript.update(events)
        if self.pending_live and visible and not self.config.args.stdout:
            self.open_live()
        if self.config.args.stdout:
            for event in events:
                if self.mode == "live" or event["type"] == "commit":
                    print(json.dumps(event, ensure_ascii=False), flush=True)
            return
        if self.editor:
            try:
                self.editor.replace(visible)
                if committed and not self.transcript.partial:
                    self.editor.close()
                    self.editor = None
                    self.transcript = Transcript()
                    self.pending_live = True
            except Exception as error:
                # The failed phrase may already be partly inserted; never replay it.
                self.skip_commit = bool(self.transcript.partial)
                committed = []
                self.fallback(error)
                print("Leaving the unverified phrase untouched; new phrases will use finalized insertion.", flush=True)
            else:
                return
        if self.preview:
            try:
                self.preview.replace(visible)
            except Exception as error:
                print(f"Live preview unavailable: {error}. Using finalized phrases.", flush=True)
                self.preview.close()
                self.preview = None
                self.mode = "final"
        for text in committed:
            try:
                if self.focus is None:
                    self.focus = InputFocus()
                editable = self.focus.can_type()
            except Exception as error:
                if self.focus:
                    self.focus.close()
                    self.focus = None
                print(f"Could not verify the focused input; skipping finalized insertion: {error}", flush=True)
                continue
            if editable:
                self.injector.type_text(text)
            else:
                print("No verified input is focused; finalized phrase skipped.", flush=True)

    def close(self):
        if self.editor:
            self.editor.close()
        if self.preview:
            self.preview.close()
        if self.focus:
            self.focus.close()
