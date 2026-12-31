import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def test_launches_from_another_directory_and_preserves_arguments(self):
        for use_venv in (True, False):
            with self.subTest(venv=use_venv), tempfile.TemporaryDirectory(prefix="dictate-launch-") as temporary:
                root = Path(temporary)
                shutil.copy2(ROOT / "whisper_dictate.sh", root / "whisper_dictate.sh")
                (root / "whisper_dictate.py").write_text(
                    'import json, os, sys\n'
                    'print(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd(), "venv": os.environ.get("DICTATE_TEST_VENV")}))\n'
                )
                if use_venv:
                    python = root / ".venv" / "bin" / "python"
                    python.parent.mkdir(parents=True)
                    python.write_text(
                        '#!/usr/bin/python3\nimport os, sys\n'
                        'os.environ["DICTATE_TEST_VENV"] = "yes"\n'
                        'os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n'
                    )
                    python.chmod(0o755)
                flags = ["--language", "en", "--output-mode", "live"]
                environment = {key: value for key, value in os.environ.items() if key != "DICTATE_TEST_VENV"}
                result = subprocess.run(["/bin/bash", str(root / "whisper_dictate.sh"), *flags],
                                        cwd="/tmp", env=environment, capture_output=True, text=True, check=True)
                output = json.loads(result.stdout)
                self.assertEqual(output["cwd"], str(root))
                self.assertEqual(output["args"], flags)
                self.assertEqual(output["venv"], "yes" if use_venv else None)
