import os
import unittest
from unittest.mock import Mock, patch

from dictation.accessibility import AccessibleTarget, EditInterrupted, OwnedText, active_paragraph, can_type, focused_field, focused_nodes, focused_target
from tests.helpers import Field


class AccessibilityTests(unittest.TestCase):
    def focus_tree(self):
        atspi = Mock()
        for role in ("FRAME", "DIALOG", "WINDOW", "APPLICATION", "TERMINAL", "DOCUMENT_WEB"):
            setattr(atspi.Role, role, role.lower())

        def field(active):
            node, window = Mock(), Mock()
            node.get_role.return_value = "entry"
            node.get_toolkit_name.return_value = "gtk"
            node.get_parent.return_value = window
            node.get_state_set.return_value.contains.side_effect = lambda state: state in (
                atspi.StateType.FOCUSED, atspi.StateType.EDITABLE)
            window.get_role.return_value = "frame"
            window.get_state_set.return_value.contains.return_value = active
            return node, window

        return atspi, field

    def test_chrome_browser_controls_override_retained_webpage_focus(self):
        atspi, field = self.focus_tree()
        webpage, window = field(True)
        webpage.get_toolkit_name.return_value = "Chromium"
        document, app = Mock(), Mock()
        document.get_role.return_value = atspi.Role.DOCUMENT_WEB
        document.get_parent.return_value = window
        webpage.get_parent.return_value = document
        app.get_role.return_value = atspi.Role.APPLICATION
        window.get_parent.return_value = app
        address, _ = field(True)
        address.get_parent.return_value = window
        atspi.Collection.get_matches.return_value = [webpage, address]
        self.assertEqual(focused_nodes(Mock(), atspi), [address])
        other, _ = field(True)
        other.get_parent.return_value = window
        atspi.Collection.get_matches.return_value = [webpage, address, other]
        self.assertEqual(focused_nodes(Mock(), atspi), [address, other])
        atspi.Collection.get_matches.return_value = [webpage, address]
        address.get_role.return_value = "button"
        address.get_state_set.return_value.contains.side_effect = lambda state: state == atspi.StateType.FOCUSED
        self.assertEqual(focused_nodes(Mock(), atspi), [address])
        atspi.Collection.get_matches.return_value = [webpage]
        self.assertEqual(focused_nodes(Mock(), atspi), [webpage])

    def test_hidden_window_matches_do_not_hide_the_active_field(self):
        atspi, field = self.focus_tree()
        hidden, _ = field(False)
        background, _ = field(False)
        active, _ = field(True)
        atspi.Collection.get_matches.return_value = [hidden, background, active]
        self.assertEqual(focused_nodes(Mock(), atspi), [active])
        self.assertEqual(atspi.Collection.get_matches.call_args.args[-2:], (0, True))

    def test_ambiguity_inside_the_active_window_is_preserved(self):
        atspi, field = self.focus_tree()
        first, window = field(True)
        second, _ = field(True)
        second.get_parent.return_value = window
        atspi.Collection.get_matches.return_value = [first, second]
        self.assertEqual(focused_nodes(Mock(), atspi), [first, second])

    def test_both_modes_resolve_focus_before_checking_editability(self):
        atspi, field = self.focus_tree()
        textbox, window = field(True)
        button, _ = field(True)
        button.get_parent.return_value = window
        button.get_state_set.return_value.contains.side_effect = lambda state: state == atspi.StateType.FOCUSED
        desktop, app = Mock(), Mock()
        desktop.get_child_count.return_value = 1
        desktop.get_child_at_index.return_value = app
        app.get_process_id.return_value = 123
        app.get_toolkit_name.return_value = "gtk"
        atspi.get_desktop.return_value = desktop
        for session in ("x11", "wayland"):
            with self.subTest(session=session), \
                 patch.dict(os.environ, {"DISPLAY": ":test", "XDG_SESSION_TYPE": session}, clear=True), \
                 patch("dictation.accessibility.focused_window", return_value="window"), \
                 patch("dictation.accessibility.subprocess.check_output", return_value="123"), \
                 patch("dictation.accessibility.AccessibleTarget") as target:
                atspi.Collection.get_matches.return_value = [textbox, button]
                self.assertFalse(can_type(atspi))
                with self.assertRaisesRegex(EditInterrupted, "multiple focused"):
                    focused_target(atspi)
                atspi.Collection.get_matches.return_value = [button]
                self.assertFalse(can_type(atspi))
                with self.assertRaisesRegex(EditInterrupted, "not editable"):
                    focused_target(atspi)
                target.assert_not_called()
                atspi.Collection.get_matches.return_value = [textbox]
                self.assertTrue(can_type(atspi))
                focused_target(atspi)
                target.assert_called_once_with(textbox, atspi)

    def test_ongoing_inline_checks_ignore_focus_retained_by_other_windows(self):
        atspi, field = self.focus_tree()
        active, window = field(True)
        hidden, _ = field(False)
        atspi.Collection.get_matches.return_value = [hidden, active]
        target = AccessibleTarget.__new__(AccessibleTarget)
        target.window = "window"
        target.injector, target.collection = Mock(), Mock()
        target.node, target.Atspi = active, atspi
        with patch("dictation.accessibility.focused_window", return_value="window"):
            self.assertTrue(target.focused())
            window.get_state_set.return_value.contains.return_value = False
            self.assertFalse(target.focused())

    def test_finalized_typing_requires_a_focused_input_or_terminal(self):
        atspi, field = self.focus_tree()
        node, _ = field(True)
        with patch("dictation.accessibility.focused_field", return_value=node):
            self.assertTrue(can_type(atspi))
            node.get_state_set.return_value.contains.side_effect = lambda state: state == atspi.StateType.FOCUSED
            node.get_role.return_value = atspi.Role.TERMINAL
            self.assertTrue(can_type(atspi))
            node.get_role.return_value = "button"
            self.assertFalse(can_type(atspi))
            node.get_state_set.return_value.contains.side_effect = lambda state: state == atspi.StateType.EDITABLE
            self.assertFalse(can_type(atspi))
        with patch("dictation.accessibility.focused_field", side_effect=EditInterrupted("No focused field")):
            self.assertFalse(can_type(atspi))

    def test_background_chromium_does_not_delay_wayland_focus_lookup(self):
        atspi, field = self.focus_tree()
        node, inactive = field(False)
        chromium, gtk, desktop = Mock(), Mock(), Mock()
        chromium.get_toolkit_name.return_value = "Chromium"
        chromium.get_child_count.return_value = 1
        chromium.get_child_at_index.return_value = inactive
        gtk.get_toolkit_name.return_value = "gtk"
        desktop.get_child_count.return_value = 2
        desktop.get_child_at_index.side_effect = [chromium, gtk]
        atspi.get_desktop.return_value = desktop
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}, clear=True), \
             patch("dictation.accessibility.focused_nodes", side_effect=[[], [node]]), \
             patch("dictation.accessibility.time.sleep") as sleep:
            self.assertIs(focused_field(atspi), node)
        sleep.assert_not_called()

    def test_supported_chromium_field_uses_the_shared_injector(self):
        node, atspi = Mock(), Mock()
        node.get_toolkit_name.return_value = "chromium"
        node.get_attributes.return_value = {"tag": "textarea"}
        atspi.Text.get_text.return_value = ""
        with patch.dict(os.environ, {"DISPLAY": ":test", "XDG_SESSION_TYPE": "x11"}), patch("dictation.accessibility.focused_window", return_value="window"), patch("dictation.injector.X11Injector") as injector:
            target = AccessibleTarget(node, atspi)
            self.assertIs(target.injector, injector.return_value)
            injector.assert_called_once_with(delay_ms=1, method="type")

    def test_terminal_input_is_rejected_before_any_typing(self):
        node, atspi = Mock(), Mock()
        node.get_toolkit_name.return_value = "chromium"
        node.get_attributes.return_value = {"tag": "textarea", "class": "xterm-helper-textarea"}
        with patch.dict(os.environ, {"DISPLAY": ":test", "XDG_SESSION_TYPE": "x11"}), patch("dictation.injector.X11Injector") as injector:
            with self.assertRaisesRegex(EditInterrupted, "Terminal input"):
                AccessibleTarget(node, atspi)
            injector.assert_not_called()
            atspi.Text.get_text.assert_not_called()

    def test_native_editor_context_is_rejected_before_any_typing(self):
        node, atspi = Mock(), Mock()
        node.get_toolkit_name.return_value = "chromium"
        node.get_attributes.return_value = {"tag": "div", "class": "native-edit-context"}
        with patch.dict(os.environ, {"DISPLAY": ":test", "XDG_SESSION_TYPE": "x11"}), patch("dictation.injector.X11Injector") as injector:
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


if __name__ == "__main__":
    unittest.main()
