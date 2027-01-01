import io
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dictation.accessibility import AccessibleTarget, OwnedText
from dictation.output import DesktopHelper, Transcript, TextOutput
from tests.helpers import Field


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.focus = Mock()
        self.focus.can_type.return_value = True
        factory = patch("dictation.output.InputFocus", return_value=self.focus)
        self.focus_factory = factory.start()
        self.addCleanup(factory.stop)

    def test_no_focused_input_discards_phrase_and_resumes_at_the_next_input(self):
        config = SimpleNamespace(output_mode="final", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        injector = Mock()
        self.focus.can_type.side_effect = [False, True]
        with patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, False)
            output.consume([{"type": "commit", "text": "No text field."}])
            injector.type_text.assert_not_called()
            output.consume([{"type": "commit", "text": "Current text field."}])
            injector.type_text.assert_called_once_with("Current text field.")
            output.close()
            self.focus.close.assert_called_once()

    def test_unavailable_focus_check_skips_typing_and_retries_next_phrase(self):
        config = SimpleNamespace(output_mode="final", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        injector = Mock()
        self.focus.can_type.side_effect = [RuntimeError("Accessibility unavailable"), True]
        with patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, False)
            output.consume([{"type": "commit", "text": "Unverified."}])
            injector.type_text.assert_not_called()
            self.focus.close.assert_called_once()
            output.consume([{"type": "commit", "text": "Verified."}])
            injector.type_text.assert_called_once_with("Verified.")
            self.assertEqual(self.focus_factory.call_count, 2)

    def test_field_is_bound_only_when_first_words_arrive(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False))
        editor = Mock()
        with patch("dictation.output.LiveEditor", return_value=editor) as factory:
            output = TextOutput(config, True)
            for _ in range(10):
                output.consume([{"type": "partial", "text": ""}])
            factory.assert_not_called()
            self.assertEqual(output.mode, "live")
            output.consume([{"type": "partial", "text": "first words"}])
            factory.assert_called_once_with()
            editor.replace.assert_called_once_with("first words")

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
        self.assertEqual(output.mode, "live")

    def test_pause_rebinds_inline_at_the_next_cursor_without_opening_preview(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False))
        first, second = Mock(), Mock()
        with patch("dictation.output.LiveEditor", side_effect=[first, second]), \
             patch("dictation.output.LivePreview") as preview:
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "First"}])
            output.consume([{"type": "commit", "text": "First."}, {"type": "boundary", "text": ""},
                            {"type": "partial", "text": "Second"}])
            first.replace.assert_called_with("First. ")
            first.close.assert_called_once()
            second.replace.assert_called_once_with("Second")
            preview.assert_not_called()
            output.close()

    def test_pause_ends_failed_phrase_and_allows_return_from_preview_to_inline(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        failed, resumed, preview, injector = Mock(), Mock(), Mock(), Mock()
        failed.replace.side_effect = RuntimeError("Focus changed")
        with patch("dictation.output.LiveEditor", side_effect=[failed, RuntimeError("unsupported"), resumed]), \
             patch("dictation.output.LivePreview", return_value=preview) as open_preview, \
             patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "Old draft"}, {"type": "boundary", "text": ""}])
            self.assertFalse(output.skip_commit)
            preview.replace.assert_called_with("")
            output.consume([{"type": "partial", "text": "New draft"}, {"type": "commit", "text": "New phrase."},
                            {"type": "boundary", "text": ""}, {"type": "partial", "text": "Back inline"}])
            injector.type_text.assert_called_once_with("New phrase.")
            resumed.replace.assert_called_once_with("Back inline")
            open_preview.assert_called_once()
            preview.close.assert_called_once()
            self.assertEqual(output.mode, "live")
            output.close()

    def test_final_mode_resumes_after_each_pause_without_trying_inline(self):
        config = SimpleNamespace(output_mode="final", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        with patch("dictation.output.LiveEditor") as editor, patch("dictation.output.LivePreview"), \
             patch("dictation.output.get_injector") as injector:
            output = TextOutput(config, True)
            output.consume([{"type": "commit", "text": "First."}, {"type": "boundary", "text": ""},
                            {"type": "commit", "text": "Second."}, {"type": "boundary", "text": ""}])
            self.assertEqual([call.args[0] for call in injector.return_value.type_text.call_args_list], ["First.", "Second."])
            editor.assert_not_called()
            self.assertEqual(output.mode, "final")
            output.close()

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

    def test_chromium_wayland_uses_preview_and_finalized_typing(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        node, atspi, preview, injector = Mock(), Mock(), Mock(), Mock()
        node.get_toolkit_name.return_value = "Chromium"
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":test"}, clear=True), \
             patch("dictation.output.LiveEditor", side_effect=lambda: AccessibleTarget(node, atspi)), \
             patch("dictation.output.LivePreview", return_value=preview), \
             patch("dictation.output.get_injector", return_value=injector), \
             patch("dictation.injector.X11Injector") as x11:
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "Draft"}])
            self.assertEqual(output.mode, "live-preview")
            preview.replace.assert_called_with("Draft")
            injector.type_text.assert_not_called()
            output.consume([{"type": "commit", "text": "Final phrase."}])
            injector.type_text.assert_called_once_with("Final phrase.")
            x11.assert_not_called()
            output.close()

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

    def test_live_failure_preserves_uncertain_phrase_and_resumes_after_commit(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        field = Field()
        owned = OwnedText(field)
        editor = Mock()
        editor.replace.side_effect = owned.replace
        preview, injector = Mock(), Mock()
        with patch("dictation.output.LiveEditor", return_value=editor), patch("dictation.output.LivePreview", return_value=preview), patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "draft"}])
            field.value += "[manual]"
            expected = field.value
            output.consume([{"type": "partial", "text": "corrected draft"}])
            self.assertEqual(field.value, expected)
            self.assertEqual(output.mode, "live-preview")
            editor.close.assert_called_once()
            preview.replace.assert_called_with("corrected draft")
            output.consume([{"type": "partial", "text": "more corrected draft"}])
            output.consume([{"type": "commit", "text": "Final draft."}, {"type": "partial", "text": "Next phrase"}])
            injector.type_text.assert_not_called()
            output.consume([{"type": "commit", "text": "Next phrase."}, {"type": "commit", "text": "Another phrase."}])
            self.assertEqual([call.args[0] for call in injector.type_text.call_args_list], ["Next phrase.", "Another phrase."])
            self.assertEqual(editor.replace.call_count, 2)

    def test_failure_on_committed_batch_does_not_replay_any_of_that_batch(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        editor, injector = Mock(), Mock()
        editor.replace.side_effect = RuntimeError("edit confirmation failed after insertion")
        with patch("dictation.output.LiveEditor", return_value=editor), patch("dictation.output.LivePreview"), patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, True)
            output.consume([{"type": "commit", "text": "First."}, {"type": "commit", "text": "Second."}])
            injector.type_text.assert_not_called()
            output.consume([{"type": "commit", "text": "Third."}])
            injector.type_text.assert_called_once_with("Third.")

    def test_preview_failure_keeps_finalized_insertion_working(self):
        config = SimpleNamespace(output_mode="final", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        preview, injector = Mock(), Mock()
        preview.replace.side_effect = RuntimeError("preview process exited")
        with patch("dictation.output.LivePreview", return_value=preview), patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, True)
            output.consume([{"type": "commit", "text": "First."}])
            output.consume([{"type": "commit", "text": "Second."}])
            self.assertEqual(output.mode, "final")
            preview.close.assert_called_once()
            self.assertEqual([call.args[0] for call in injector.type_text.call_args_list], ["First.", "Second."])

    def test_empty_commit_also_ends_the_uncertain_phrase(self):
        config = SimpleNamespace(output_mode="live", args=SimpleNamespace(stdout=False), typing_backend="auto", typing_delay_ms=1, typing_method="type")
        editor, injector = Mock(), Mock()
        editor.replace.side_effect = RuntimeError("helper exited")
        with patch("dictation.output.LiveEditor", return_value=editor), patch("dictation.output.LivePreview"), patch("dictation.output.get_injector", return_value=injector):
            output = TextOutput(config, True)
            output.consume([{"type": "partial", "text": "uncertain"}])
            output.consume([{"type": "commit", "text": ""}, {"type": "commit", "text": "Next phrase."}])
            injector.type_text.assert_called_once_with("Next phrase.")


if __name__ == "__main__":
    unittest.main()
