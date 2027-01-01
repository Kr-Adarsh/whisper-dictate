import subprocess
import socket
import tempfile
import unittest
from unittest.mock import patch

from dictation.injector import WaylandInjector, get_injector, _ydotool_socket_alive


class WaylandInjectorTests(unittest.TestCase):
    def test_existing_daemon_sockets_are_recognized_without_restarting_or_unlinking(self):
        for socket_type in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            with self.subTest(socket_type=socket_type), tempfile.TemporaryDirectory() as directory, \
                 socket.socket(socket.AF_UNIX, socket_type) as server:
                path = directory + "/ydotool.sock"
                server.bind(path)
                if socket_type == socket.SOCK_STREAM:
                    server.listen(4)
                self.assertTrue(_ydotool_socket_alive(path))
                with patch("dictation.injector._ydotool_socket_paths", return_value=[path]), \
                     patch("dictation.injector.subprocess.Popen") as start, \
                     patch("dictation.injector.os.unlink") as unlink:
                    injector = WaylandInjector(backend="ydotool")
                    injector._ensure_ydotoold()
                    self.assertTrue(injector._ydotoold_ready)
                    start.assert_not_called()
                    unlink.assert_not_called()

    def test_auto_falls_back_from_wtype_to_ydotool_and_remembers_it(self):
        calls = []

        def fake_run(command, capture_output, text):
            calls.append(command)
            if command[0] == "wtype":
                return subprocess.CompletedProcess(command, 1, "", "Compositor does not support the virtual keyboard protocol\n")
            return subprocess.CompletedProcess(command, 0, "", "")

        with patch("dictation.injector.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), patch("dictation.injector.subprocess.run", side_effect=fake_run), patch("dictation.injector._ydotool_socket_alive", return_value=True), patch.dict("os.environ", {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"}):
            injector = get_injector("auto", delay_ms=1)
            injector.type_text("Hello world")
            injector.type_text("Second phrase")

        self.assertEqual([cmd[0] for cmd in calls], ["wtype", "ydotool", "ydotool"])
        self.assertEqual(calls[1], ["ydotool", "type", "--key-delay", "1", "Hello world "])
        self.assertEqual(calls[2], ["ydotool", "type", "--key-delay", "1", "Second phrase "])

    def test_ydotool_error_with_zero_exit_code_is_caught(self):
        result = subprocess.CompletedProcess(
            ["ydotool"], 0, "", "ydotool: type: error: unrecognised option '-d'\n"
        )
        with patch("dictation.injector.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), patch("dictation.injector.subprocess.run", return_value=result), patch("dictation.injector._ydotool_socket_alive", return_value=True):
            injector = get_injector("ydotool", delay_ms=1)
            with self.assertRaisesRegex(RuntimeError, "ydotool failed"):
                injector.type_text("Hello")

    def test_ydotoold_autostarts_when_socket_is_missing(self):
        alive_states = iter([False, True])
        with patch("dictation.injector.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), \
             patch("dictation.injector._ydotool_socket_alive", side_effect=lambda path: next(alive_states)), \
             patch("dictation.injector._ydotool_socket_paths", return_value=["/tmp/nonexistent-ydotool.sock"]), \
             patch("dictation.injector.os.access", return_value=True), \
             patch("dictation.injector.subprocess.Popen") as popen, \
             patch("dictation.injector.subprocess.run", return_value=subprocess.CompletedProcess(["ydotool"], 0, "", "")):
            injector = get_injector("ydotool", delay_ms=1)
            injector.type_text("Hello")

        popen.assert_called_once()
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/ydotoold"])
        self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_ydotoold_not_started_when_socket_already_alive(self):
        with patch("dictation.injector.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), \
             patch("dictation.injector._ydotool_socket_alive", return_value=True), \
             patch("dictation.injector.subprocess.Popen") as popen, \
             patch("dictation.injector.subprocess.run", return_value=subprocess.CompletedProcess(["ydotool"], 0, "", "")):
            injector = get_injector("ydotool", delay_ms=1)
            injector.type_text("Hello")

        popen.assert_not_called()

    def test_ydotoold_not_started_without_uinput_write_access(self):
        with patch("dictation.injector.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), \
             patch("dictation.injector._ydotool_socket_alive", return_value=False), \
             patch("dictation.injector._ydotool_socket_paths", return_value=["/tmp/nonexistent-ydotool.sock"]), \
             patch("dictation.injector.os.access", return_value=False), \
             patch("dictation.injector.subprocess.Popen") as popen, \
             patch("dictation.injector.subprocess.run", return_value=subprocess.CompletedProcess(["ydotool"], 0, "", "")):
            injector = get_injector("ydotool", delay_ms=1)
            injector.type_text("Hello")

        popen.assert_not_called()

    def test_explicit_ydotool_skips_wtype_even_when_installed(self):
        with patch("dictation.injector.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), patch("dictation.injector.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run, patch("dictation.injector._ydotool_socket_alive", return_value=True):
            injector = get_injector("ydotool", delay_ms=2)
            injector.type_text("Hello")

        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][0], "ydotool")

    def test_explicit_wtype_raises_without_fallback(self):
        result = subprocess.CompletedProcess(["wtype"], 1, "", "Compositor does not support the virtual keyboard protocol")
        with patch("dictation.injector.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), patch("dictation.injector.subprocess.run", return_value=result) as run:
            injector = get_injector("wtype", delay_ms=1)
            with self.assertRaisesRegex(RuntimeError, "wtype failed"):
                injector.type_text("Hello")

        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][0], "wtype")

    def test_whitespace_only_text_is_ignored(self):
        with patch("dictation.injector.shutil.which", return_value="/usr/bin/wtype"), patch("dictation.injector.subprocess.run") as run:
            WaylandInjector().type_text("   \n\t ")

        run.assert_not_called()

    def test_all_wayland_tools_failing_reports_combined_error(self):
        def fake_run(command, capture_output, text):
            return subprocess.CompletedProcess(command, 1, "", f"{command[0]} error")

        with patch("dictation.injector.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), patch("dictation.injector.subprocess.run", side_effect=fake_run), patch("dictation.injector._ydotool_socket_alive", return_value=True):
            injector = WaylandInjector()
            with self.assertRaisesRegex(RuntimeError, "wtype failed.*ydotool failed.*xdotool failed"):
                injector.type_text("Hello")
