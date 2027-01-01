#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  cat <<EOF
Usage:
  ./install.sh                  Install TinyASR only (default, lightweight)
  ./install.sh --whisper        Install Faster-Whisper (CPU) without TinyASR
  ./install.sh --whisper-cuda   Install Faster-Whisper (CUDA, large download) without TinyASR
  ./install.sh --help           Show this message
EOF
}

case "${1:-}" in
  --help) usage; exit 0 ;;
  ""|--tinyasr) MODE=tinyasr ;;
  --whisper) MODE=whisper ;;
  --whisper-cuda) MODE=whisper-cuda ;;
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
  echo "Unsupported distro: install python3 (+venv/pip/dev), portaudio, GTK3 + AT-SPI GI bindings, curl, a C compiler, and xdotool (X11) or wtype/ydotool (Wayland) manually."
  exit 1
fi

SESSION="x11"
if [ "${XDG_SESSION_TYPE:-}" = "wayland" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
  SESSION="wayland"
elif [ "${XDG_SESSION_TYPE:-}" != "x11" ] && [ -z "${DISPLAY:-}" ]; then
  SESSION="unknown"
fi

echo "Using package manager: $PKGMGR (session: $SESSION)"
echo

PKGS=()
WHISPER_PKGS=()
case "$PKGMGR" in
  apt)
    PKGS=(python3 python3-venv python3-pip python3-dev build-essential portaudio19-dev libportaudio2 curl python3-gi gir1.2-gtk-3.0 gir1.2-atspi-2.0)
    WHISPER_PKGS=(ffmpeg libsndfile1)
    ;;
  dnf)
    PKGS=(python3 python3-pip python3-devel make automake gcc gcc-c++ portaudio-devel curl python3-gobject gtk3 at-spi2-core)
    WHISPER_PKGS=(ffmpeg-free libsndfile)
    ;;
  pacman)
    PKGS=(python python-virtualenv base-devel portaudio curl python-gobject gtk3 at-spi2-core)
    WHISPER_PKGS=(ffmpeg libsndfile)
    ;;
  zypper)
    PKGS=(python3 python3-pip python3-devel gcc gcc-c++ make portaudio-devel libportaudio2 curl python3-gobject typelib-1_0-Gtk-3_0 typelib-1_0-Atspi-2_0)
    WHISPER_PKGS=(ffmpeg libsndfile1)
    ;;
esac

if [ "$MODE" != "tinyasr" ]; then
  PKGS+=("${WHISPER_PKGS[@]}")
else
  PKGS+=(patch)
fi
if [ "$SESSION" = "wayland" ]; then
  PKGS+=(wtype ydotool)
  if [ "$PKGMGR" = "apt" ] && command -v apt-cache >/dev/null 2>&1 && apt-cache show ydotoold >/dev/null 2>&1; then
    PKGS+=(ydotoold)
  fi
else
  PKGS+=(xdotool)
  [ "$MODE" != "tinyasr" ] && PKGS+=(xclip)
fi

case "$PKGMGR" in
  apt)    sudo apt update && sudo apt install -y "${PKGS[@]}" ;;
  dnf)    sudo dnf install -y "${PKGS[@]}" ;;
  pacman) sudo pacman -Sy --noconfirm "${PKGS[@]}" ;;
  zypper) sudo zypper install -y "${PKGS[@]}" ;;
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
  echo "TinyASR ready. Ensure ASR_BACKEND=tinyasr in .env, then run ./whisper_dictate.sh"
else
  if [ "$MODE" = whisper-cuda ]; then
    if ! "$PYTHON" -m pip install --upgrade torch --index-url https://download.pytorch.org/whl/cu121; then
      echo "CUDA wheel installation failed; trying CPU PyTorch."
      "$PYTHON" -m pip install --upgrade torch --index-url https://download.pytorch.org/whl/cpu
    fi
  else
    "$PYTHON" -m pip install --upgrade torch --index-url https://download.pytorch.org/whl/cpu
  fi
  "$PYTHON" -m pip install -r requirements.txt
  echo "Whisper ready. Set ASR_BACKEND=whisper in .env, then run ./whisper_dictate.sh"
fi

echo
echo "Setup complete. Shortcut command: $PROJECT_DIR/whisper_dictate.sh"
echo "Run ./whisper_dictate.sh --doctor anytime to check your setup."

if [ "$SESSION" = "unknown" ]; then
  echo "Note: display session not detected; installed xdotool. If you use Wayland, install wtype/ydotool or rerun inside your desktop session."
elif [ "$SESSION" = "wayland" ]; then
  echo "Note: on Wayland, global ESC may not stop recording; press the shortcut again to stop."
  if [ ! -w /dev/uinput ]; then
    echo "Note: /dev/uinput is not writable by $USER. For ydotool (needed on GNOME Wayland), grant access:"
    echo "  sudo usermod -aG input \"$USER\""
    echo "  echo 'KERNEL==\"uinput\", GROUP=\"input\", MODE=\"0660\", OPTIONS+=\"static_node=uinput\"' | sudo tee /etc/udev/rules.d/80-uinput.rules"
    echo "  sudo udevadm control --reload-rules && sudo udevadm trigger   # then log out and back in"
  fi
fi
if [ "$MODE" = "tinyasr" ]; then
  echo "Optional: install xclip only for TYPING_METHOD=paste, and ffmpeg only for scripts/benchmark_asr.py."
elif [ "$SESSION" = "wayland" ]; then
  echo "Optional: install xclip only if you switch to X11 with TYPING_METHOD=paste."
fi
