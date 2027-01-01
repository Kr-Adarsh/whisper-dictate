"""Read-only environment checks for troubleshooting across Linux distros."""
import importlib.util
import os
import shutil
import subprocess
import sys

from .injector import _ydotool_socket_alive, _ydotool_socket_paths


def _status(level: str, label: str, detail: str, fix: str | None = None):
    return (level, label, detail, fix)


def _check_system_gi(gi_namespace: str, version: str):
    code = (
        "import gi; "
        f"gi.require_version({gi_namespace!r}, {version!r}); "
        f"from gi.repository import {gi_namespace}"
    )
    try:
        result = subprocess.run(
            ["/usr/bin/python3", "-c", code],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _gi_fix_hint():
    if shutil.which("apt"):
        return "sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-atspi-2.0"
    if shutil.which("dnf"):
        return "sudo dnf install python3-gobject gtk3 at-spi2-core"
    if shutil.which("pacman"):
        return "sudo pacman -S python-gobject gtk3 at-spi2-core"
    if shutil.which("zypper"):
        return "sudo zypper install python3-gobject typelib-1_0-Gtk-3_0 typelib-1_0-Atspi-2_0"
    return "Install PyGObject, GTK 3, and AT-SPI 2.0 bindings for /usr/bin/python3"


def collect_checks(cfg):
    checks = []

    session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    wayland_display = os.environ.get("WAYLAND_DISPLAY", "")
    display = os.environ.get("DISPLAY", "")
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    is_wayland = "wayland" in session_type or bool(wayland_display)
    is_gnome = "gnome" in desktop.lower()

    if is_wayland:
        detail = f"Wayland ({desktop or 'unknown desktop'})"
        if display:
            detail += f", XWayland {display}"
        else:
            detail += ", no XWayland DISPLAY"
        checks.append(_status("PASS", "Display", detail))
    elif display:
        checks.append(_status("PASS", "Display", f"X11 {display} ({desktop or 'unknown desktop'})"))
    else:
        checks.append(_status("WARN", "Display", "No DISPLAY or WAYLAND_DISPLAY detected"))

    # Python dependencies for the configured backend (no heavy model imports).
    checks.append(_status("PASS", "Python", f"{sys.executable} ({sys.version.split()[0]})"))
    missing = [pkg for pkg in ("sounddevice", "numpy", "pynput") if importlib.util.find_spec(pkg) is None]
    if cfg.asr_backend == "whisper":
        for pkg in ("faster_whisper", "torch"):
            if importlib.util.find_spec(pkg) is None:
                missing.append(pkg)
    if missing:
        fix = "./install.sh" if cfg.asr_backend == "tinyasr" else "./install.sh --whisper"
        checks.append(_status("FAIL", "Python deps", f"Missing: {', '.join(missing)}", fix))
    else:
        checks.append(_status("PASS", "Python deps", f"Core dependencies found for {cfg.asr_backend}"))

    if cfg.asr_backend == "tinyasr":
        missing_files = [
            str(path) for path in (cfg.tinyasr_library, cfg.tinyasr_model, cfg.tinyasr_vad)
            if not path.exists()
        ]
        if missing_files:
            checks.append(_status("FAIL", "TinyASR files", f"Missing: {', '.join(missing_files)}",
                                  "./install.sh"))
        else:
            checks.append(_status("PASS", "TinyASR files", f"Library, model, and VAD present ({cfg.tiny_lang})"))

    # Typing backend checks.
    has_xdotool = shutil.which("xdotool") is not None
    has_wtype = shutil.which("wtype") is not None
    has_ydotool = shutil.which("ydotool") is not None
    has_ydotoold = shutil.which("ydotoold") is not None
    has_xclip = shutil.which("xclip") is not None

    if is_wayland:
        if has_wtype or has_ydotool or has_xdotool:
            found = [name for name, ok in (("wtype", has_wtype), ("ydotool", has_ydotool), ("xdotool", has_xdotool)) if ok]
            checks.append(_status("PASS", "Typing tools", ", ".join(found)))
        else:
            checks.append(_status("FAIL", "Typing tools", "No Wayland typing tool found",
                                  "Install wtype or ydotool (plus ydotoold on Debian/Ubuntu)"))

        if is_gnome and not has_ydotool:
            checks.append(_status("WARN", "GNOME Wayland", "wtype is unsupported by GNOME Mutter; install ydotool",
                                  "sudo apt install ydotool ydotoold" if shutil.which("apt") else "Install ydotool"))

        if has_ydotool:
            if os.access("/dev/uinput", os.W_OK):
                checks.append(_status("PASS", "/dev/uinput", "Writable by current user"))
            else:
                checks.append(_status("WARN", "/dev/uinput", "Not writable by current user (ydotool may fail)",
                                      'sudo usermod -aG input "$USER" (and add a udev rule for uinput)'))
            if any(_ydotool_socket_alive(path) for path in _ydotool_socket_paths()):
                checks.append(_status("PASS", "ydotoold", "Daemon socket is active"))
            elif has_ydotoold:
                checks.append(_status("PASS", "ydotoold", "Installed (will auto-start when needed)"))
            else:
                checks.append(_status("WARN", "ydotoold", "Not running and ydotoold binary not found (may drop keys)",
                                      "sudo apt install ydotoold" if shutil.which("apt") else "Ensure ydotoold is installed and running"))
        checks.append(_status("WARN", "Global ESC", "May not fire in native Wayland apps; press the shortcut again to stop"))
    else:
        if has_xdotool:
            checks.append(_status("PASS", "Typing tools", "xdotool found"))
        else:
            checks.append(_status("FAIL", "Typing tools", "xdotool not found", "Rerun ./install.sh or install xdotool"))
        if cfg.typing_method == "paste" and not has_xclip:
            checks.append(_status("WARN", "Clipboard", "TYPING_METHOD=paste is set, but xclip is missing",
                                  "Install xclip or set TYPING_METHOD=type"))

    # System Python GTK/AT-SPI helpers.
    has_gtk = _check_system_gi("Gtk", "3.0")
    has_atspi = _check_system_gi("Atspi", "2.0")
    if has_gtk:
        note = "Gtk 3.0 OK"
        if is_wayland and not display:
            note += " (no XWayland DISPLAY; preview may go behind windows)"
        checks.append(_status("PASS", "Preview (GTK)", note))
    else:
        checks.append(_status("WARN", "Preview (GTK)", "Missing under /usr/bin/python3 (preview disabled)", _gi_fix_hint()))

    if has_atspi:
        checks.append(_status("PASS", "Input focus (AT-SPI)", "Atspi 2.0 OK under /usr/bin/python3"))
    else:
        checks.append(_status("FAIL", "Input focus (AT-SPI)", "Missing under /usr/bin/python3 (cannot verify inputs for typing)", _gi_fix_hint()))

    # Audio device check without opening a recording stream.
    if "sounddevice" not in missing:
        try:
            import sounddevice as sd
            default_in = sd.default.device[0]
            if default_in is None or default_in < 0:
                checks.append(_status("WARN", "Microphone", "No default input device configured"))
            else:
                dev = sd.query_devices(default_in)
                checks.append(_status("PASS", "Microphone", f"[{default_in}] {dev['name']}"))
        except Exception as error:
            checks.append(_status("WARN", "Microphone", f"Could not query audio devices: {error}"))

    return checks


def run_doctor(cfg) -> int:
    checks = collect_checks(cfg)
    failed = False
    for level, label, detail, fix in checks:
        print(f"[{level}] {label}: {detail}")
        if fix:
            print(f"       Fix: {fix}")
        if level == "FAIL":
            failed = True
    return 1 if failed else 0
