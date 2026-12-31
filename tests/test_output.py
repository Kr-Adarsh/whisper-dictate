import unittest
import os

from dictation.accessibility import AccessibleTarget, EditInterrupted, OwnedText, active_paragraph
from dictation.backends.tinyasr import TinyASRSession, words_text
from dictation.output import DesktopHelper, Transcript, TextOutput
import io
from types import SimpleNamespace
from unittest.mock import Mock, patch


class Field:
    def __init__(self):
        self.value = "before | after"
        self.position = 7
        self.focus = True
        self.selection = False

    def read(self): return self.value
    def caret(self): return self.position
    def selected(self): return self.selection
    def focused(self): return self.focus
    def set_caret(self, offset): self.position = offset
    def replace_range(self, start, end, text): self.value = self.value[:start] + text + self.value[end:]


class OutputTests(unittest.TestCase):
    def test_native_editor_context_is_rejected_before_any_typing(self):
        node, atspi = Mock(), Mock()
        node.get_toolkit_name.return_value = "chromium"
        node.get_attributes.return_value = {"tag": "div", "class": "native-edit-context"}
        with patch.dict(os.environ, {"DISPLAY": ":test", "XDG_SESSION_TYPE": "x11"}), patch("injector.X11Injector") as injector:
            with self.assertRaisesRegex(EditInterrupted, "native editing context"):
                AccessibleTarget(node, atspi)
            injector.assert_not_called()
            atspi.Text.get_text.assert_not_called()

    def test_structured_editor_uses_only_the_paragraph_with_the_caret(self):
        field, atspi = Mock(), Mock()
        paragraphs = [Mock(), Mock(), Mock()]
        atspi.Role.PARAGRAPH = "paragraph"
        field.get_child_count.return_value = len(paragraphs)
        field.get_child_at_index.side_effect = paragraphs.__getitem__
        offsets = {}
        for index, paragraph in enumerate(paragraphs):
            paragraph.get_role.return_value = "paragraph"
            offsets[paragraph.get_text_iface()] = 1 if index == 1 else -1
        atspi.Text.get_caret_offset.side_effect = offsets.__getitem__
        self.assertIs(active_paragraph(field, atspi), paragraphs[1])
        offsets[paragraphs[0].get_text_iface()] = 0
        with self.assertRaises(EditInterrupted):
            active_paragraph(field, atspi)
        for text in offsets:
            offsets[text] = -1
        with self.assertRaises(EditInterrupted):
            active_paragraph(field, atspi)

    def test_structured_placeholder_does_not_shift_the_owned_text_range(self):
        target = AccessibleTarget.__new__(AccessibleTarget)
        target.Atspi, target.text, target.field_text, target.injector = Mock(), Mock(), Mock(), Mock()
        target.contenteditable = True
        target.paragraph = Mock()
        target.paragraph.get_child_count.return_value = 1
        target.paragraph.get_child_at_index.return_value.get_attributes.return_value = {"tag": "::before"}
        target.Atspi.Text.get_text.return_value = "\ufffc\n"
        target.Atspi.Text.get_caret_offset.return_value = 1
        self.assertEqual(target.read(), "")
        self.assertEqual(target.caret(), 0)
        target.Atspi.Text.get_text.return_value = "First phrase.\u00a0"
        target.Atspi.Text.get_caret_offset.return_value = 14
        self.assertEqual(target.read(), "First phrase. ")
        self.assertEqual(target.caret(), 14)
        target.Atspi.Text.get_n_selections.side_effect = lambda text: int(text is target.field_text)
        self.assertTrue(target.selected())
        target.paragraph.get_child_at_index.return_value.get_attributes.return_value = {"tag": "span"}
        target.Atspi.Text.get_text.return_value = "\ufffc"
        with self.assertRaises(EditInterrupted):
            target.read()

    def test_chromium_space_normalization_preserves_character_offsets(self):
        target = AccessibleTarget.__new__(AccessibleTarget)
        target.Atspi, target.text, target.injector = Mock(), Mock(), Mock()
        target.paragraph = None
        target.contenteditable = False
        raw = "before\u00a0Let's see if :\u00a0\u00a0"
        target.Atspi.Text.get_text.return_value = raw
        self.assertEqual(target.read(), "before Let's see if :  ")
        self.assertEqual(len(target.read()), len(raw))
        target.injector = None
        self.assertEqual(target.read(), raw)

    def test_empty_contenteditable_placeholder_is_not_a_typed_newline(self):
        target = AccessibleTarget.__new__(AccessibleTarget)
        target.Atspi, target.text, target.injector = Mock(), Mock(), Mock()
        target.paragraph = None
        target.contenteditable = True
        target.Atspi.Text.get_text.return_value = "\n"
        target.Atspi.Text.get_caret_offset.return_value = 0
        self.assertEqual(target.read(), "")
        target.Atspi.Text.get_caret_offset.return_value = 1
        self.assertEqual(target.read(), "\n")
        target.contenteditable = False
        target.Atspi.Text.get_caret_offset.return_value = 0
        self.assertEqual(target.read(), "\n")

    def keyboard_target(self):
        field = Field()
        field.value, field.position = "before word| after", 11
        target = AccessibleTarget.__new__(AccessibleTarget)
        for name in ("read", "caret", "selected", "focused"):
            setattr(target, name, getattr(field, name))
        target.injector = Mock()
        target.progress = Mock()

        def backspace():
            field.value = field.value[:field.position - 1] + field.value[field.position:]
            field.position -= 1

        def type_exact(text):
            field.value = field.value[:field.position] + text + field.value[field.position:]
            field.position += len(text)

        target.injector.backspace.side_effect = backspace
        target.injector.type_exact.side_effect = type_exact
        return target, field

    def test_keyboard_correction_needs_no_selection_or_paste(self):
        target, field = self.keyboard_target()
        target.replace_range(10, 11, "ld")
        self.assertEqual(field.value, "before world| after")
        self.assertEqual(field.position, 12)
        self.assertFalse(field.selection)
        target.injector.backspace.assert_called_once()
        target.injector.type_exact.assert_called_once_with("ld")

    def test_each_keyboard_deletion_checks_focus_again(self):
        target, field = self.keyboard_target()
        delete = target.injector.backspace.side_effect

        def lose_focus():
            delete()
            field.focus = False

        target.injector.backspace.side_effect = lose_focus
        with self.assertRaises(EditInterrupted):
            target.replace_range(7, 11, "world")
        target.injector.backspace.assert_called_once()
        target.injector.type_exact.assert_not_called()
        self.assertEqual(field.value, "before wor| after")

    def test_long_keyboard_insertion_reports_progress_and_rechecks_focus(self):
        target, field = self.keyboard_target()
        insert = target.injector.type_exact.side_effect

        def lose_focus(text):
            insert(text)
            field.focus = False

        target.injector.type_exact.side_effect = lose_focus
        with self.assertRaises(EditInterrupted):
            target.replace_range(11, 11, "a" * 200)
        target.injector.type_exact.assert_called_once_with("a" * 64)
        target.progress.assert_called_once()
        self.assertEqual(field.value, "before word" + "a" * 64 + "| after")

    def test_unsupported_unicode_stops_before_any_keyboard_edit(self):
        target, field = self.keyboard_target()
        with self.assertRaises(EditInterrupted):
            target.replace_range(7, 11, "café")
        target.injector.backspace.assert_not_called()
        target.injector.type_exact.assert_not_called()
        self.assertEqual(field.value, "before word| after")

    def test_chromium_ambiguous_focus_is_rejected(self):
        target = AccessibleTarget.__new__(AccessibleTarget)
        target.window = None
        target.injector, target.node, target.collection, target.Atspi = Mock(), Mock(), Mock(), Mock()
        with patch("dictation.accessibility.focused_nodes", return_value=[target.node, Mock()]):
            self.assertFalse(target.focused())
        target.node.clear_cache.assert_not_called()

    def test_revision_preserves_surrounding_text_and_unicode(self):
        field = Field()
        owned = OwnedText(field)
        owned.replace("Hello word")
        owned.replace("Hello world 👋")
        owned.replace("Hello world 👋. ")
        self.assertEqual(field.value, "before Hello world 👋. | after")
        self.assertEqual(field.position, 22)

    def test_correction_keeps_unchanged_words_after_the_change(self):
        field = Field()
        owned = OwnedText(field)
        suffix = " followed by many unchanged words" * 5
        owned.replace("Hello word" + suffix)
        with patch.object(field, "replace_range", wraps=field.replace_range) as replace:
            owned.replace("Hello world" + suffix)
            replace.assert_called_once_with(16, 16, "l")
        self.assertEqual(field.value, "before Hello world" + suffix + "| after")
        self.assertEqual(field.position, 7 + len("Hello world" + suffix))

    def test_correction_keeps_a_long_unchanged_middle(self):
        field = Field()
        owned = OwnedText(field)
        middle = " these words stay exactly as they were" * 15
        owned.replace("First" + middle + " old ending")
        original = field.replace_range
        removed = []

        def replace(start, end, text):
            removed.append(field.value[start:end])
            original(start, end, text)

        with patch.object(field, "replace_range", side_effect=replace):
            owned.replace("Next" + middle + " new ending")
        self.assertLess(sum(map(len, removed)), 20)
        self.assertEqual(field.value, "before Next" + middle + " new ending| after")

    def test_verification_retries_a_transient_accessibility_error(self):
        predicate = Mock(side_effect=[EditInterrupted("placeholder is updating"), False, True])
        AccessibleTarget.wait_for(predicate)
        self.assertEqual(predicate.call_count, 3)

    def test_persistent_accessibility_error_still_stops_the_edit(self):
        error = EditInterrupted("field is unavailable")
        with patch("dictation.accessibility.time.monotonic", side_effect=[0, 1]):
            with self.assertRaises(EditInterrupted) as stopped:
                AccessibleTarget.wait_for(Mock(side_effect=error))
        self.assertIs(stopped.exception.__cause__, error)

    def test_unicode_is_rejected_before_any_of_several_keyboard_corrections(self):
        field = Field()
        field.injector = Mock()
        owned = OwnedText(field)
        owned.replace("First middle old ending")
        with patch.object(field, "replace_range") as mutation:
            with self.assertRaises(EditInterrupted):
                owned.replace("Fírst middle new ending")
            mutation.assert_not_called()
        self.assertEqual(field.value, "before First middle old ending| after")

    def test_temporary_focus_state_does_not_stop_an_unchanged_field(self):
        field = Field()
        owned = OwnedText(field)
        field.focused = Mock(side_effect=[False, True])
        owned.check()
        self.assertEqual(field.value, "before | after")

    def test_edit_between_separate_corrections_prevents_the_next_mutation(self):
        field = Field()
        owned = OwnedText(field)
        owned.replace("First middle old ending")
        replace = field.replace_range

        def manual_edit(start, end, text):
            replace(start, end, text)
            field.value += "[manual]"

        with patch.object(field, "replace_range", side_effect=manual_edit) as mutation:
            with self.assertRaises(EditInterrupted):
                owned.replace("Next middle new ending")
            self.assertEqual(mutation.call_count, 1)
        self.assertTrue(field.value.endswith("[manual]"))

    def test_unchanged_partial_does_not_check_or_edit_field(self):
        field = Field()
        owned = OwnedText(field)
        field.focus = False
        owned.replace("")
        self.assertEqual(field.value, "before | after")
        with self.assertRaises(EditInterrupted):
            owned.replace("first words")

    def test_field_is_bound_only_when_first_words_arrive(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False))
        editor = Mock()
        with patch("dictation.output.LiveEditor", return_value=editor) as factory:
            output = TextOutput(config, True)
            for _ in range(10):
                output.consume([{"type": "partial", "text": ""}])
            factory.assert_not_called()
            self.assertFalse(output.disabled)
            output.consume([{"type": "partial", "text": "first words"}])
            factory.assert_called_once_with()
            editor.replace.assert_called_once_with("first words")

    def test_manual_changes_prevent_any_further_edit(self):
        for change in ("text", "caret", "focus", "selection"):
            with self.subTest(change=change):
                field = Field()
                owned = OwnedText(field)
                owned.replace("draft")
                if change == "text": field.value += "manual"
                elif change == "caret": field.position -= 1
                elif change == "focus": field.focus = False
                else: field.selection = True
                expected = field.value
                with self.assertRaises(EditInterrupted): owned.replace("corrected")
                self.assertEqual(field.value, expected)

    def test_manual_edit_between_committed_phrases_is_preserved(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False))
        field = Field()
        editors = []

        def open_editor():
            owned = OwnedText(field)
            editor = Mock()
            editor.replace.side_effect = owned.replace
            editors.append(editor)
            return editor

        with patch("dictation.output.LiveEditor", side_effect=open_editor):
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "First word"}])
            output.consume([{"type": "commit", "text": "First words."}, {"type": "partial", "text": ""}])
            editors[0].close.assert_called_once()
            field.position = 0
            field.replace_range(field.position, field.position, "[manual] ")
            field.position += len("[manual] ")
            output.consume([{"type": "partial", "text": "Next word"}])
            output.consume([{"type": "commit", "text": "Next words."}])
            editors[1].close.assert_called_once()
        self.assertEqual(field.value, "[manual] Next words. before First words. | after")
        self.assertFalse(output.disabled)

    def test_commit_with_unfinished_words_keeps_the_existing_guard(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False))
        editor = Mock()
        with patch("dictation.output.LiveEditor", return_value=editor) as factory:
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "First words"}])
            output.consume([{"type": "commit", "text": "First words."}, {"type": "partial", "text": "Next"}])
            factory.assert_called_once()
            editor.close.assert_not_called()
            editor.replace.assert_called_with("First words. Next")

    def test_commit_replaces_partial_without_duplication(self):
        transcript = Transcript()
        self.assertEqual(transcript.update([{"type": "partial", "text": "Hello word"}]), ("Hello word", []))
        visible, added = transcript.update([{"type": "commit", "text": "Hello world."}, {"type": "partial", "text": "Next"}])
        self.assertEqual(visible, "Hello world. Next")
        self.assertEqual(added, ["Hello world."])
        visible, added = transcript.update([{"type": "commit", "text": "Next sentence."}, {"type": "partial", "text": ""}])
        self.assertEqual(visible, "Hello world. Next sentence. ")

    def test_native_event_normalization(self):
        self.assertEqual(words_text([{"text": "你"}, {"text": "好", "join": True}]), "你好")
        events = TinyASRSession.events(b'[{"type":"eou","at":1},{"type":"partial","open":[{"text":"Hello"}],"tail":[{"text":"world"}]}]')
        self.assertEqual(events, [{"type": "partial", "text": "Hello world"}])

    def test_unavailable_accessibility_falls_back_before_typing(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        injector = Mock()
        with patch("dictation.output.LiveEditor", side_effect=RuntimeError("unsupported field")), patch("dictation.output.LivePreview", side_effect=RuntimeError("no display")), patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "tentative"}])
        injector.type_text.assert_not_called()
        output.consume([{"type": "commit", "text": "Final words."}])
        injector.type_text.assert_called_once_with("Final words.")

    def test_preview_shows_partials_but_only_commits_are_inserted(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        preview, injector = Mock(), Mock()
        with patch("dictation.output.LiveEditor", side_effect=RuntimeError("unsupported field")), patch("dictation.output.LivePreview", return_value=preview), patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "Hello word"}])
        self.assertEqual(output.mode, "live-preview")
        preview.replace.assert_called_with("Hello word")
        injector.type_text.assert_not_called()
        output.consume([{"type": "commit", "text": "Hello world."}, {"type": "partial", "text": "Next"}])
        preview.replace.assert_called_with("Hello world. Next")
        injector.type_text.assert_called_once_with("Hello world.")
        output.close()
        preview.close.assert_called_once()

    def test_final_mode_shows_preview_and_only_inserts_commits(self):
        config = SimpleNamespace(output_mode="final", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        preview, injector = Mock(), Mock()
        with patch("dictation.output.LiveEditor") as editor, patch("dictation.output.LivePreview", return_value=preview), patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "Hello word"}])
            preview.replace.assert_called_with("Hello word")
            injector.type_text.assert_not_called()
            output.consume([{"type": "commit", "text": "Hello world."}])
            injector.type_text.assert_called_once_with("Hello world.")
            editor.assert_not_called()
            self.assertEqual(output.mode, "final")
            output.close()
            preview.close.assert_called_once()

    def test_crashed_accessibility_helper_reports_cause(self):
        helper = DesktopHelper.__new__(DesktopHelper)
        helper.process = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(), stderr=io.BytesIO(b"AT-SPI: Couldn't connect to accessibility bus"))
        with patch("dictation.output.selectors.DefaultSelector") as selector:
            selector.return_value.__enter__.return_value.select.return_value = [True]
            with self.assertRaisesRegex(RuntimeError, "accessibility bus is unavailable"):
                helper.request({"command": "begin"})

    def test_helper_waits_for_completion_after_progress(self):
        helper = DesktopHelper.__new__(DesktopHelper)
        helper.process = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b'{"progress": true}\n{"progress": true}\n{"ok": true}\n'))
        with patch("dictation.output.selectors.DefaultSelector") as selector:
            ready = selector.return_value.__enter__.return_value.select
            ready.return_value = [True]
            helper.replace("corrected")
            self.assertEqual(ready.call_count, 3)

    def test_helper_progress_does_not_hide_a_stalled_edit(self):
        helper = DesktopHelper.__new__(DesktopHelper)
        helper.process = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b'{"progress": true}\n'))
        with patch("dictation.output.selectors.DefaultSelector") as selector:
            selector.return_value.__enter__.return_value.select.side_effect = [[True], []]
            with self.assertRaisesRegex(RuntimeError, "stopped responding"):
                helper.replace("corrected")

    def test_live_edit_failure_never_falls_back_to_keystrokes(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False))
        editor = Mock()
        editor.replace.side_effect = RuntimeError("cursor changed")
        with patch("dictation.output.LiveEditor", return_value=editor), patch("dictation.output.get_injector") as injector:
            output = TextOutput(config, True)
            with self.assertRaises(RuntimeError):
                output.consume([{"type": "partial", "text": "draft"}])
            output.consume([{"type": "commit", "text": "final"}])
            injector.assert_not_called()
            self.assertEqual(editor.replace.call_count, 1)


if __name__ == "__main__":
    unittest.main()
