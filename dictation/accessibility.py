"""System-Python helper for guarded live edits through Linux AT-SPI.

Run as a JSON-lines subprocess so the project's venv does not need system GI
packages. Unsupported fields are reported before any edit is made.
"""
import json
from difflib import SequenceMatcher
import os
from pathlib import Path
import subprocess
import sys
import time


class EditInterrupted(RuntimeError):
    pass


def focused_window():
    return subprocess.check_output(["xdotool", "getwindowfocus"], stderr=subprocess.DEVNULL, text=True, timeout=0.5).strip()


def focused_nodes(collection, Atspi):
    states = [Atspi.StateType.FOCUSED]
    rule = Atspi.MatchRule.new(Atspi.StateSet.new(states), Atspi.CollectionMatchType.ALL,
                              {}, Atspi.CollectionMatchType.ALL, [], Atspi.CollectionMatchType.ALL,
                              [], Atspi.CollectionMatchType.ALL, False)
    # Chrome retains focused flags in inactive windows.
    matches = Atspi.Collection.get_matches(collection, rule, Atspi.CollectionSortOrder.CANONICAL, 0, True)
    matches = [node for node in matches if in_active_window(node, Atspi)]
    if len(matches) > 1 and "chromium" in matches[0].get_toolkit_name().lower():
        # Browser controls take focus away from the page, whose focused flag can linger.
        browser_controls = [node for node in matches if not in_web_document(node, Atspi)]
        if browser_controls:
            matches = browser_controls
    return matches


def in_web_document(node, Atspi):
    while node is not None and node.get_role() != Atspi.Role.APPLICATION:
        if node.get_role() == Atspi.Role.DOCUMENT_WEB:
            return True
        node = node.get_parent()
    return False


def in_active_window(node, Atspi):
    while node is not None:
        role = node.get_role()
        if role in (Atspi.Role.FRAME, Atspi.Role.DIALOG, Atspi.Role.WINDOW):
            node.clear_cache()
            return node.get_state_set().contains(Atspi.StateType.ACTIVE)
        if role == Atspi.Role.APPLICATION:
            break
        node = node.get_parent()
    return False


def active_paragraph(node, Atspi):
    matches = []
    for index in range(node.get_child_count()):
        child = node.get_child_at_index(index)
        if child.get_role() != Atspi.Role.PARAGRAPH:
            continue
        text = child.get_text_iface()
        if text is not None and Atspi.Text.get_caret_offset(text) >= 0:
            matches.append(child)
    if len(matches) != 1:
        raise EditInterrupted("This structured editor does not expose a single active paragraph")
    return matches[0]


class OwnedText:
    """Own one insertion range; reject changes to text, focus or the caret."""
    def __init__(self, target):
        self.target = target
        self.original = target.read()
        self.start = target.caret()
        self.current = ""
        if self.start < 0 or self.start > len(self.original) or target.selected() or not target.focused():
            raise EditInterrupted("Select an editable field with an empty selection")

    def expected(self):
        return self.original[:self.start] + self.current + self.original[self.start:]

    def check(self):
        try:
            AccessibleTarget.wait_for(lambda: self.target.focused() and not self.target.selected()
                and self.target.caret() == self.start + len(self.current)
                and self.target.read() == self.expected())
        except EditInterrupted:
            raise EditInterrupted("Focus, cursor or text changed; inline correction cancelled to preserve your edits") from None

    def replace(self, text):
        if text == self.current:
            return
        if getattr(self.target, "injector", None) and not text.isascii():
            raise EditInterrupted("This text needs Unicode input support; live typing stopped before insertion")
        self.check()
        common = 0
        for old, new in zip(self.current, text):
            if old != new:
                break
            common += 1
        old_end, new_end = len(self.current), len(text)
        while old_end > common and new_end > common and self.current[old_end - 1] == text[new_end - 1]:
            old_end -= 1
            new_end -= 1
        old, new = self.current[common:old_end], text[common:new_end]
        for kind, left, right, new_left, new_right in reversed(SequenceMatcher(None, old, new, autojunk=False).get_opcodes()):
            if kind == "equal":
                continue
            left, right = common + left, common + right
            replacement = new[new_left:new_right]
            self.target.set_caret(self.start + right)
            self.target.replace_range(self.start + left, self.start + right, replacement)
            self.current = self.current[:left] + replacement + self.current[right:]
            self.target.set_caret(self.start + len(self.current))
            self.check()


class AccessibleTarget:
    def __init__(self, node, Atspi):
        self.node, self.Atspi = node, Atspi
        self.progress = lambda: None
        self.field_text = self.text = node.get_text_iface()
        self.paragraph = None
        self.edit = node.get_editable_text_iface()
        if self.text is None:
            raise EditInterrupted("This field does not expose editable text")
        toolkit = node.get_toolkit_name().lower()
        self.injector = None
        self.window = None
        self.contenteditable = False
        if "chromium" in toolkit:
            if not os.environ.get("DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland":
                raise EditInterrupted("Chromium inline revisions currently require X11")
            attributes = node.get_attributes()
            classes = attributes.get("class", "").split()
            if "xterm-helper-textarea" in classes:
                raise EditInterrupted("Terminal input uses the live preview and finalized phrases")
            if "native-edit-context" in classes:
                raise EditInterrupted("This editor uses a native editing context; using the live preview")
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from dictation.injector import X11Injector
            self.injector = X11Injector(delay_ms=1, method="type")
            self.contenteditable = attributes.get("tag") not in (None, "input", "textarea")
            if self.contenteditable and "\ufffc" in Atspi.Text.get_text(self.text, 0, -1):
                self.paragraph = active_paragraph(node, Atspi)
                self.text = self.paragraph.get_text_iface()
            if not self.injector.has_xdotool:
                raise EditInterrupted("Chromium inline revisions require xdotool")
            if any(ord(char) > 0xFFFF for char in self.read()):
                raise EditInterrupted("Chromium inline revisions do not yet support fields containing emoji")
            self.window = focused_window()
            self.collection = node.get_application().get_collection_iface()
        elif "gtk" not in toolkit or self.edit is None:
            raise EditInterrupted("This application's text editing interface is not supported")

    def focused(self):
        if self.window and focused_window() != self.window:
            return False
        if self.injector:
            # Chromium can retain web-field focus while its address bar is focused.
            matches = focused_nodes(self.collection, self.Atspi)
            if len(matches) != 1 or matches[0] != self.node:
                return False
        self.node.clear_cache()
        states = self.node.get_state_set()
        return states.contains(self.Atspi.StateType.FOCUSED) and states.contains(self.Atspi.StateType.EDITABLE) and not states.contains(self.Atspi.StateType.DEFUNCT)

    def read(self):
        text = self.Atspi.Text.get_text(self.text, 0, -1)
        text = text[self.placeholder_prefix(text):]
        # Chromium contenteditables preserve trailing spaces as NBSPs.
        if self.injector:
            if self.contenteditable and "\ufffc" in text:
                raise EditInterrupted("Inline editing is unavailable around embedded objects")
            text = text.replace("\u00a0", " ")
            if self.contenteditable and text == "\n" and self.caret() == 0:
                return ""  # An empty contenteditable's placeholder line break.
        return text

    def caret(self):
        offset = self.Atspi.Text.get_caret_offset(self.text)
        if self.paragraph and offset >= 0:
            offset -= self.placeholder_prefix(self.Atspi.Text.get_text(self.text, 0, -1))
        return offset

    def placeholder_prefix(self, text):
        if self.paragraph and text.startswith("\ufffc") and self.paragraph.get_child_count():
            child = self.paragraph.get_child_at_index(0)
            if child.get_attributes().get("tag") == "::before":
                return 1
        return 0

    def selected(self):
        return (self.Atspi.Text.get_n_selections(self.text) != 0
                or bool(self.paragraph and self.Atspi.Text.get_n_selections(self.field_text)))

    @staticmethod
    def wait_for(predicate):
        deadline = time.monotonic() + 0.3
        while True:
            error = None
            try:
                if predicate():
                    return
            except Exception as failure:
                error = failure
            if time.monotonic() >= deadline:
                raise EditInterrupted("The application did not confirm the text or cursor update") from error
            time.sleep(0.005)

    def replace_range(self, start, end, text):
        if self.injector:
            original = self.read()
            if not text.isascii():
                raise EditInterrupted("This text needs Unicode input support; live typing stopped before insertion")
            while end > start:
                self.check_position(original, end)
                self.injector.backspace()
                original = original[:end - 1] + original[end:]
                end -= 1
                self.wait_for(lambda: self.read() == original and not self.selected() and self.caret() == end)
                self.progress()
            self.check_position(original, start)
            for offset in range(0, len(text), 64):
                chunk = text[offset:offset + 64]
                self.check_position(original, start)
                self.injector.type_exact(chunk)
                original = original[:start] + chunk + original[start:]
                start += len(chunk)
                self.wait_for(lambda: self.read() == original and not self.selected() and self.caret() == start)
                self.progress()
        else:
            if start != end and not self.Atspi.EditableText.delete_text(self.edit, start, end):
                raise EditInterrupted("The application refused a live correction")
            if text and not self.Atspi.EditableText.insert_text(self.edit, start, text, len(text.encode("utf-8"))):
                raise EditInterrupted("The application refused text insertion")

    def check_position(self, expected, caret):
        self.wait_for(lambda: self.focused() and not self.selected() and self.caret() == caret and self.read() == expected)

    def set_caret(self, offset):
        if self.caret() == offset:
            return
        native_offset = offset + self.placeholder_prefix(self.Atspi.Text.get_text(self.text, 0, -1))
        if not self.Atspi.Text.set_caret_offset(self.text, native_offset):
            raise EditInterrupted("The application refused to position the cursor")
        if self.injector:
            self.wait_for(lambda: self.caret() == offset)


def focused_field(Atspi):
    desktop = Atspi.get_desktop(0)
    active_pid = None
    if os.environ.get("DISPLAY") and os.environ.get("XDG_SESSION_TYPE") != "wayland":
        try:
            active_pid = int(subprocess.check_output(["xdotool", "getwindowpid", focused_window()],
                stderr=subprocess.DEVNULL, text=True, timeout=0.5).strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    for index in range(desktop.get_child_count()):
        try:
            app = desktop.get_child_at_index(index)
            if active_pid and app.get_process_id() != active_pid:
                continue
            collection = app.get_collection_iface()
            if collection is None:
                continue
            matches = focused_nodes(collection, Atspi)
            if not matches and "chromium" in app.get_toolkit_name().lower():
                if not active_pid and not any(in_active_window(app.get_child_at_index(child), Atspi)
                                              for child in range(app.get_child_count())):
                    continue
                # Chromium enables its web accessibility tree on this request.
                for child in range(app.get_child_count()):
                    app.get_child_at_index(child).get_attributes()
                deadline = time.monotonic() + 0.5
                while not matches and time.monotonic() < deadline:
                    time.sleep(0.05)
                    matches = focused_nodes(collection, Atspi)
            if matches:
                if len(matches) != 1:
                    raise EditInterrupted("The application reports multiple focused text fields")
                node = matches[0]
                if node.get_role() == Atspi.Role.PASSWORD_TEXT:
                    raise EditInterrupted("Live mode is unavailable in password fields")
                return node
        except EditInterrupted:
            raise
        except Exception:
            continue
    raise EditInterrupted("Focused field is not accessible; using finalized phrases")


def focused_target(Atspi):
    node = focused_field(Atspi)
    node.clear_cache()
    if not node.get_state_set().contains(Atspi.StateType.EDITABLE):
        raise EditInterrupted("Focused control is not editable; using finalized phrases")
    return AccessibleTarget(node, Atspi)


def can_type(Atspi):
    try:
        node = focused_field(Atspi)
        node.clear_cache()
        states = node.get_state_set()
        return (states.contains(Atspi.StateType.FOCUSED)
                and not states.contains(Atspi.StateType.DEFUNCT)
                and (states.contains(Atspi.StateType.EDITABLE) or node.get_role() == Atspi.Role.TERMINAL))
    except EditInterrupted:
        return False


def main():
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi
    Atspi.init()
    Atspi.set_timeout(250, 1000)
    owned = None
    for line in sys.stdin:
        try:
            request = json.loads(line)
            if request["command"] == "focus":
                print(json.dumps({"ok": True, "editable": can_type(Atspi)}), flush=True)
                continue
            if request["command"] == "begin":
                target = focused_target(Atspi)
                if request.get("progress"):
                    target.progress = lambda: print('{"progress": true}', flush=True)
                owned = OwnedText(target)
            elif request["command"] == "replace":
                if owned is None:
                    raise EditInterrupted("No live text range")
                owned.replace(request["text"])
            elif request["command"] == "end":
                break
            else:
                raise ValueError("Unknown accessibility command")
            response = {"ok": True}
        except Exception as error:
            response = {"ok": False, "error": str(error)}
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        main()
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}), flush=True)
