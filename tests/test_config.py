import os
import unittest
from unittest.mock import patch

from config import Config


class ConfigTests(unittest.TestCase):
    def test_backends_use_their_own_language_setting(self):
        for backend, expected in (("whisper", "auto"), ("tinyasr", "en")):
            with self.subTest(backend=backend), patch.dict(os.environ, {
                "ASR_BACKEND": backend, "whisp_lang": "auto", "tiny_lang": "en", "LANGUAGE": "hi"
            }, clear=True):
                self.assertEqual(Config().language, expected)

    def test_cli_backend_switch_uses_its_language_setting(self):
        with patch.dict(os.environ, {"ASR_BACKEND": "tinyasr", "whisp_lang": "hi", "tiny_lang": "en"}, clear=True):
            config = Config()
            with patch("sys.argv", ["dictate", "--backend", "whisper"]):
                config.parse_cli_args()
            self.assertEqual(config.language, "hi")
            self.assertEqual(config.model_name, "small")

    def test_cli_language_overrides_the_selected_backend(self):
        with patch.dict(os.environ, {"ASR_BACKEND": "whisper", "whisp_lang": "auto", "tiny_lang": "en"}, clear=True):
            with patch("sys.argv", ["dictate", "--backend", "tinyasr", "--language", "hi"]):
                self.assertEqual(Config().parse_cli_args().language, "hi")

    def test_default_languages_ignore_desktop_locale(self):
        with patch.dict(os.environ, {"LANGUAGE": "hi"}, clear=True):
            config = Config()
            self.assertEqual((config.whisp_lang, config.tiny_lang, config.language), ("en", "en", "en"))

    def test_tinyasr_pause_accepts_native_timing_and_rejects_invalid_values(self):
        for value in ("0", "0.48", "0.7", "-1", "0.2", "nan", "inf"):
            with self.subTest(value=value), patch.dict(os.environ, {"TINYASR_PAUSE_SECONDS": value}), \
                 patch("sys.argv", ["dictate"]), patch("sys.stderr"):
                if value in ("0", "0.48", "0.7"):
                    self.assertEqual(Config().parse_cli_args().tinyasr_pause_seconds, float(value))
                else:
                    with self.assertRaises(SystemExit):
                        Config().parse_cli_args()


if __name__ == "__main__":
    unittest.main()
