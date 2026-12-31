#!/usr/bin/env python3
"""Shortcut entry point. Heavy dependencies stay in the background process."""
import sys

from config import config


def main():
    config.parse_cli_args()
    if config.args.doctor:
        from dictation.doctor import run_doctor
        sys.exit(run_doctor(config))
    from dictation.service import run
    run(config)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Whisper Dictate: {error}", file=sys.stderr)
        sys.exit(1)
