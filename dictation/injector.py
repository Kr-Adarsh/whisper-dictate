"""Shared X11 and Wayland insertion of finalized text."""
import os
import shutil
import socket
import subprocess
import time


class BaseInjector:
    def type_text(self, text: str):
        raise NotImplementedError


class X11Injector(BaseInjector):
    def __init__(self, delay_ms: int = 1, method: str = "type"):
        self.delay_ms = delay_ms
        self.method = method
        self.has_xdotool = shutil.which("xdotool") is not None
        self.has_xclip = shutil.which("xclip") is not None

        if not self.has_xdotool:
            print("Warning: xdotool not found.")

    def type_text(self, text: str):
        if not text:
            return

        clean_text = text.replace("\r", "").replace("\n", " ").strip()
        if not clean_text:
            return
        self.type_exact(clean_text + " ")

    def type_exact(self, text: str):
        if not text:
            return

        if self.method == "paste" and self.has_xclip and self.has_xdotool:
            self._paste_text(text)
        elif self.has_xdotool:
            subprocess.run([
                "xdotool", "type",
                "--clearmodifiers",
                "--delay", str(self.delay_ms),
                "--",
                text
            ], check=True, stdout=subprocess.DEVNULL)
        else:
            raise RuntimeError("xdotool is required for X11 text insertion")

    def backspace(self):
        subprocess.run(["xdotool", "key", "--clearmodifiers", "BackSpace"], check=True, stdout=subprocess.DEVNULL)

    def _paste_text(self, text: str):
        try:
            proc = subprocess.Popen(["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE)
            proc.communicate(input=text.encode("utf-8"))
            if proc.returncode:
                raise RuntimeError("xclip failed to populate the clipboard")
            subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], check=True)
        except Exception as e:
            raise RuntimeError(f"Paste error: {e}") from e


def _ydotool_socket_paths() -> list[str]:
    configured = os.environ.get("YDOTOOL_SOCKET")
    if configured:
        return [configured]
    paths = []
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_dir:
        paths.append(os.path.join(runtime_dir, ".ydotool_socket"))
    paths.append("/tmp/.ydotool_socket")
    return paths


def _ydotool_socket_alive(path: str) -> bool:
    for socket_type in (socket.SOCK_DGRAM, socket.SOCK_STREAM):
        with socket.socket(socket.AF_UNIX, socket_type) as sock:
            sock.settimeout(0.25)
            try:
                sock.connect(path)
                return True
            except OSError:
                continue
    return False


class WaylandInjector(BaseInjector):
    def __init__(self, delay_ms: int = 1, backend: str = "auto"):
        self.delay_ms = delay_ms
        self.backend = backend
        self.has_wtype = backend in ("auto", "wtype") and shutil.which("wtype") is not None
        self.has_ydotool = backend in ("auto", "ydotool") and shutil.which("ydotool") is not None
        self.has_xdotool = backend == "auto" and shutil.which("xdotool") is not None
        self._ydotoold_ready = False

    def _ensure_ydotoold(self):
        if self._ydotoold_ready:
            return
        paths = _ydotool_socket_paths()
        if any(_ydotool_socket_alive(path) for path in paths):
            self._ydotoold_ready = True
            return
        ydotoold = shutil.which("ydotoold")
        if not ydotoold or not os.access("/dev/uinput", os.W_OK):
            return
        # Remove stale sockets owned by us so ydotoold can bind again.
        for path in paths:
            try:
                if os.path.exists(path) and os.stat(path).st_uid == os.getuid():
                    os.unlink(path)
            except OSError:
                pass
        try:
            subprocess.Popen(
                [ydotoold],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as error:
            print(f"Could not start ydotoold: {error}")
            return
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if any(_ydotool_socket_alive(path) for path in paths):
                self._ydotoold_ready = True
                return
            time.sleep(0.05)

    def _run(self, command: list[str]):
        if command[0] == "ydotool":
            self._ensure_ydotoold()
        result = subprocess.run(command, capture_output=True, text=True)
        output = "\n".join(part.strip() for part in (result.stderr, result.stdout) if part and part.strip())
        if command[0] == "ydotool" and "ydotoold backend unavailable" in output:
            self._ydotoold_ready = False
        # ydotool 0.1.8 exits 0 even on "error: unrecognised option ..."
        if result.returncode != 0 or (command[0] == "ydotool" and ": error:" in output):
            detail = output or f"exit status {result.returncode}"
            raise RuntimeError(f"{command[0]} failed: {detail}")

    def type_text(self, text: str):
        if not text:
            return

        clean_text = text.replace("\r", "").replace("\n", " ").strip()
        if not clean_text:
            return
        clean_text += " "

        attempts = []
        if self.has_wtype:
            attempts.append(("wtype", ["wtype", "-d", str(self.delay_ms), clean_text]))
        if self.has_ydotool:
            # --key-delay works on both ydotool 0.1.8 and 1.x; -d does not exist in 0.1.8.
            attempts.append(("ydotool", ["ydotool", "type", "--key-delay", str(self.delay_ms), clean_text]))
        if self.has_xdotool:
            attempts.append(("xdotool", ["xdotool", "type", "--clearmodifiers", "--delay", str(self.delay_ms), "--", clean_text]))

        if not attempts:
            if self.backend in ("wtype", "ydotool"):
                raise RuntimeError(f"{self.backend} is not available")
            raise RuntimeError("No typing tool found; install wtype or ydotool")

        errors = []
        for tool, command in attempts:
            try:
                self._run(command)
                return
            except (OSError, RuntimeError) as error:
                errors.append(str(error))
                if self.backend != "auto":
                    raise RuntimeError(str(error)) from error
                # Don't keep retrying a tool this compositor/session rejected.
                setattr(self, f"has_{tool}", False)
                if len(errors) < len(attempts):
                    next_tool = attempts[len(errors)][0]
                    print(f"{error}; falling back to {next_tool}.")

        raise RuntimeError("; ".join(errors))


def get_injector(backend: str = "auto", delay_ms: int = 1, method: str = "type") -> BaseInjector:
    if backend == "xdotool":
        return X11Injector(delay_ms=delay_ms, method=method)
    elif backend in ("ydotool", "wtype"):
        return WaylandInjector(delay_ms=delay_ms, backend=backend)

    session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    wayland_display = os.environ.get("WAYLAND_DISPLAY", "")

    if "wayland" in session_type or wayland_display:
        return WaylandInjector(delay_ms=delay_ms)
    return X11Injector(delay_ms=delay_ms, method=method)
