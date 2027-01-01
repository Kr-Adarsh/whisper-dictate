from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dictation.doctor import collect_checks


class DoctorTests(unittest.TestCase):
    def setUp(self):
        audio = SimpleNamespace(default=SimpleNamespace(device=(-1, -1)))
        modules = patch.dict("sys.modules", {"sounddevice": audio})
        modules.start()
        self.addCleanup(modules.stop)

    def _cfg(self, **overrides):
        base = {
            "asr_backend": "tinyasr",
            "tiny_lang": "en",
            "typing_method": "type",
            "tinyasr_library": SimpleNamespace(exists=lambda: True),
            "tinyasr_model": SimpleNamespace(exists=lambda: True),
            "tinyasr_vad": SimpleNamespace(exists=lambda: True),
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    def test_reports_gnome_wayland_checks(self):
        env = {
            "XDG_SESSION_TYPE": "wayland",
            "WAYLAND_DISPLAY": "wayland-0",
            "DISPLAY": ":1",
            "XDG_CURRENT_DESKTOP": "ubuntu:GNOME",
        }
        with patch.dict("os.environ", env, clear=True), \
             patch("dictation.doctor.shutil.which", side_effect=lambda name: f"/usr/bin/{name}" if name in ("wtype", "ydotool", "ydotoold", "apt") else None), \
             patch("dictation.doctor.os.access", return_value=True), \
             patch("dictation.doctor._ydotool_socket_alive", return_value=False), \
             patch("dictation.doctor._check_system_gi", return_value=True), \
             patch("dictation.doctor.importlib.util.find_spec", return_value=object()):
            checks = {label: (level, detail) for level, label, detail, _ in collect_checks(self._cfg())}

        self.assertEqual(checks["Display"][0], "PASS")
        self.assertIn("Wayland", checks["Display"][1])
        self.assertEqual(checks["Typing tools"][0], "PASS")
        self.assertEqual(checks["/dev/uinput"][0], "PASS")
        self.assertEqual(checks["ydotoold"][0], "PASS")
        self.assertEqual(checks["Global ESC"][0], "WARN")

    def test_flags_missing_xdotool_on_x11(self):
        env = {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}
        with patch.dict("os.environ", env, clear=True), \
             patch("dictation.doctor.shutil.which", return_value=None), \
             patch("dictation.doctor._check_system_gi", return_value=False), \
             patch("dictation.doctor.importlib.util.find_spec", return_value=object()):
            checks = {label: (level, detail) for level, label, detail, _ in collect_checks(self._cfg())}

        self.assertEqual(checks["Typing tools"][0], "FAIL")
        self.assertEqual(checks["Preview (GTK)"][0], "WARN")
        self.assertEqual(checks["Input focus (AT-SPI)"][0], "FAIL")
