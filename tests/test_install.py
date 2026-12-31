import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class InstallTests(unittest.TestCase):
    def run_install(self, flag=None, **failures):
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
            arguments = ["/bin/bash", str(root / "install.sh")] + ([flag] if flag else [])
            result = subprocess.run(arguments,
                                    env=environment, capture_output=True, text=True)
            commands = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
            return result, commands

    def test_cuda_failure_uses_cpu_before_installing_whisper(self):
        for failure in ({}, {"FAIL_CUDA": "1"}):
            with self.subTest(failure=failure):
                result, commands = self.run_install("--cuda", **failure)
                self.assertEqual(result.returncode, 0, result.stderr)
                installs = [" ".join(command) for command in commands if "--index-url" in command]
                self.assertEqual(len(installs), 2 if failure else 1)
                self.assertIn("cu121", installs[0])
                if failure:
                    self.assertIn("/whl/cpu", installs[1])
                self.assertEqual(commands[-1][-2:], ["-r", "requirements.txt"])

    def test_cpu_failure_stops_the_installation(self):
        for flag in (None, "--cpu"):
            with self.subTest(flag=flag):
                result, commands = self.run_install(flag, FAIL_CPU="1")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any("requirements.txt" in command for command in commands))

    def test_tinyasr_does_not_install_whisper_or_torch(self):
        result, commands = self.run_install("--tinyasr")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any("requirements-tinyasr.txt" in command for command in commands))
        self.assertEqual(commands[-1][-2:], ["scripts/setup_tinyasr.py", "--install-rust"])
        self.assertFalse(any("torch" in command or "requirements.txt" in command for command in commands))

    def test_invalid_option_exits_before_installing_anything(self):
        result, commands = self.run_install("--unknown")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(commands, [])
