import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class InstallTests(unittest.TestCase):
    def run_install(self, flag=None, env_overrides=None, **failures):
        with tempfile.TemporaryDirectory(prefix="dictate-install-") as temporary:
            root = Path(temporary)
            shutil.copy2(ROOT / "install.sh", root / "install.sh")
            for directory in (root / "bin", root / ".venv" / "bin"):
                directory.mkdir(parents=True)
            stub = '''#!/usr/bin/python3
import json, os, sys
from pathlib import Path
with open(os.environ["INSTALL_TRACE"], "a") as trace:
    trace.write(json.dumps([Path(sys.argv[0]).name, *sys.argv[1:]]) + "\\n")
args = " ".join(sys.argv[1:])
if "cu121" in args and os.environ.get("FAIL_CUDA"): sys.exit(1)
if "/whl/cpu" in args and os.environ.get("FAIL_CPU"): sys.exit(1)
'''
            for path in (root / "bin" / "sudo", root / ".venv" / "bin" / "python"):
                path.write_text(stub)
                path.chmod(0o755)
            trace = root / "commands.jsonl"
            environment = {**os.environ, **failures, "INSTALL_TRACE": str(trace),
                           "PATH": str(root / "bin") + os.pathsep + os.environ["PATH"]}
            if env_overrides:
                environment.update(env_overrides)
            arguments = ["/bin/bash", str(root / "install.sh")] + ([flag] if flag else [])
            result = subprocess.run(arguments,
                                    env=environment, capture_output=True, text=True)
            commands = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
            return result, commands

    def test_default_and_tinyasr_skip_whisper_and_torch(self):
        for flag in (None, "--tinyasr"):
            with self.subTest(flag=flag):
                result, commands = self.run_install(flag)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(any("requirements-tinyasr.txt" in command for command in commands))
                self.assertEqual(commands[-1][-2:], ["scripts/setup_tinyasr.py", "--install-rust"])
                self.assertFalse(any("torch" in command or "requirements.txt" in command for command in commands))

    def test_whisper_cuda_failure_uses_cpu_before_installing_whisper(self):
        for failure in ({}, {"FAIL_CUDA": "1"}):
            with self.subTest(failure=failure):
                result, commands = self.run_install("--whisper-cuda", **failure)
                self.assertEqual(result.returncode, 0, result.stderr)
                installs = [" ".join(command) for command in commands if "--index-url" in command]
                self.assertEqual(len(installs), 2 if failure else 1)
                self.assertIn("cu121", installs[0])
                if failure:
                    self.assertIn("/whl/cpu", installs[1])
                self.assertEqual(commands[-1][-2:], ["-r", "requirements.txt"])
                self.assertFalse(any("setup_tinyasr.py" in command for command in commands))

    def test_whisper_cpu_failure_stops_the_installation(self):
        result, commands = self.run_install("--whisper", FAIL_CPU="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any("requirements.txt" in command for command in commands))
        self.assertFalse(any("setup_tinyasr.py" in command for command in commands))

    def test_invalid_option_exits_before_installing_anything(self):
        for flag in ("--unknown", "--cpu", "--cuda"):
            with self.subTest(flag=flag):
                result, commands = self.run_install(flag)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(commands, [])

    def test_selects_only_needed_system_packages_for_x11_and_wayland(self):
        _, x11_cmds = self.run_install(env_overrides={"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "", "DISPLAY": ":0"})
        x11_install = " ".join(next(cmd for cmd in x11_cmds if "install" in cmd and cmd[0] == "sudo"))
        self.assertIn("xdotool", x11_install)
        self.assertNotIn("ydotool", x11_install)
        self.assertNotIn("ffmpeg", x11_install)
        self.assertNotIn("libsndfile", x11_install)
        self.assertNotIn("xclip", x11_install)
        if "apt " in x11_install:
            self.assertIn("python3-gi", x11_install)
            self.assertIn("gir1.2-gtk-3.0", x11_install)
            self.assertIn("gir1.2-atspi-2.0", x11_install)

        _, wl_cmds = self.run_install(env_overrides={"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"})
        wl_install = " ".join(next(cmd for cmd in wl_cmds if "install" in cmd and cmd[0] == "sudo"))
        self.assertIn("wtype", wl_install)
        self.assertIn("ydotool", wl_install)
        self.assertNotIn("xdotool", wl_install)
        self.assertNotIn("ffmpeg", wl_install)
        self.assertNotIn("libsndfile", wl_install)
        self.assertNotIn("xclip", wl_install)

    def test_whisper_mode_keeps_ffmpeg_and_libsndfile(self):
        _, whisper_cmds = self.run_install("--whisper", env_overrides={"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "", "DISPLAY": ":0"})
        whisper_install = " ".join(next(cmd for cmd in whisper_cmds if "install" in cmd and cmd[0] == "sudo"))
        self.assertIn("ffmpeg", whisper_install)
        self.assertIn("libsndfile", whisper_install)
        self.assertIn("xdotool", whisper_install)
        self.assertIn("xclip", whisper_install)
