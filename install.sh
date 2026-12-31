#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  cat <<EOF
Usage:
  ./install.sh          Install CPU-only (default)
  ./install.sh --cuda   Install CUDA-enabled PyTorch (large download)
  ./install.sh --tinyasr Install TinyASR without PyTorch/Faster-Whisper
  ./install.sh --help   Show this message
EOF
}

case "${1:-}" in
  --help) usage; exit 0 ;;
  ""|--cpu) MODE=cpu ;;
  --cuda|-cuda) MODE=cuda ;;
  --tinyasr) MODE=tinyasr ;;
  *) usage; exit 1 ;;
esac
if [ "$#" -gt 1 ]; then
  usage
  exit 1
fi

echo "Project dir: $PROJECT_DIR"
echo

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required but not found. Please install Python 3 and retry."
  exit 1
fi

PKGMGR=""
if command -v apt >/dev/null 2>&1; then
    PKGMGR="apt"
elif command -v dnf >/dev/null 2>&1; then
    PKGMGR="dnf"
elif command -v pacman >/dev/null 2>&1; then
    PKGMGR="pacman"
elif command -v zypper >/dev/null 2>&1; then
    PKGMGR="zypper"
else
    echo "Unsupported distro: please install python3, python3-venv, ffmpeg, xdotool, libsndfile, portaudio (system packages) manually."
    exit 1
fi

echo "Using package manager: $PKGMGR"
echo

case "$PKGMGR" in
  apt)
    sudo apt update
    sudo apt install -y python3 python3-venv python3-pip ffmpeg xdotool xclip build-essential libsndfile1 portaudio19-dev libportaudio2 curl ydotool
    ;;
  dnf)
    sudo dnf install -y python3 python3-venv python3-pip ffmpeg xdotool xclip make automake gcc gcc-c++ libsndfile portaudio-devel curl ydotool
    ;;
  pacman)
    sudo pacman -Sy --noconfirm python python-virtualenv ffmpeg xdotool xclip base-devel libsndfile portaudio curl ydotool
    ;;
  zypper)
    sudo zypper install -y python3 python3-venv python3-pip ffmpeg xdotool xclip libsndfile1 libportaudio0 curl ydotool
    ;;
esac

cd "$PROJECT_DIR"
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

PYTHON="$PROJECT_DIR/.venv/bin/python"
"$PYTHON" -m pip install --upgrade pip setuptools wheel

if [ "$MODE" = tinyasr ]; then
  "$PYTHON" -m pip install -r requirements-tinyasr.txt
  "$PYTHON" scripts/setup_tinyasr.py --install-rust
  echo "TinyASR ready. Set ASR_BACKEND=tinyasr in .env, then run ./whisper_dictate.sh"
else
  if [ "$MODE" = cuda ]; then
    if ! "$PYTHON" -m pip install --upgrade torch --index-url https://download.pytorch.org/whl/cu121; then
      echo "CUDA wheel installation failed; trying CPU PyTorch."
      "$PYTHON" -m pip install --upgrade torch --index-url https://download.pytorch.org/whl/cpu
    fi
  else
    "$PYTHON" -m pip install --upgrade torch --index-url https://download.pytorch.org/whl/cpu
  fi
  "$PYTHON" -m pip install -r requirements.txt
fi

echo "Setup complete. Shortcut command: $PROJECT_DIR/whisper_dictate.sh"
