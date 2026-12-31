"""Per-project background process and a small local-socket control client."""
import fcntl
import json
import os
import queue
import signal
import socket
import subprocess
import sys
import time

from config import PROJECT_DIR

RUNTIME = PROJECT_DIR / ".local" / "run"
SOCKET = RUNTIME / "control.sock"
LOG = RUNTIME / "service.log"


def request(command, settings=None):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(30)
        client.connect(str(SOCKET))
        client.sendall(json.dumps({"command": command, **(settings or {})}).encode() + b"\n")
        with client.makefile("rb") as stream:
            raw = stream.readline(65536)
        if not raw:
            raise RuntimeError(f"Background process disconnected; see {LOG}")
        return json.loads(raw)


def serve(config, recording=False):
    from .backends import load_backend
    from .session import RecordingSession
    RUNTIME.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(RUNTIME, 0o700)
    with (RUNTIME / "service.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Whisper Dictate is already running")
        SOCKET.unlink(missing_ok=True)
        backend = load_backend(config)
        commands = queue.Queue()
        session = None
        last_error = None
        last_output_mode = None
        exiting = False
        old_handlers = {}

        def enqueue_stop():
            commands.put("stop")

        def handle(command, settings):
            nonlocal session, exiting, last_error, last_output_mode
            if command in ("quit", "stop") or command == "toggle" and session:
                if session:
                    current, session = session, None
                    current.stop()
                    last_error = current.error
                    last_output_mode = current.output_mode
                if command == "quit" or recording:
                    exiting = True
            elif command in ("start", "toggle"):
                if not session:
                    expected = (config.asr_backend, config.model_name, config.language, config.device)
                    supplied = tuple(settings.get(key, value) for key, value in zip(("backend", "model", "language", "device"), expected))
                    if supplied != expected:
                        raise RuntimeError("Model settings changed. Run ./whisper_dictate.sh --quit, then launch again.")
                    mode = settings.get("output_mode", config.output_mode)
                    if mode not in ("live", "final"):
                        raise ValueError("Unknown output mode")
                    config.output_mode = mode
                    last_error = None
                    current = RecordingSession(backend, config, enqueue_stop)
                    try:
                        current.start()
                    except Exception as error:
                        last_error = str(error)
                        raise
                    session = current
            elif command != "status":
                raise ValueError("Unknown command")
            state = "stopped" if exiting else "recording" if session else "ready"
            return {"ok": True, "state": state, "backend": config.asr_backend,
                    "output_mode": session.output_mode if session else last_output_mode or config.output_mode,
                    "requested_output_mode": config.output_mode, "pid": os.getpid(), "error": last_error}

        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                old_handlers[sig] = signal.signal(sig, lambda *_: commands.put("quit"))
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(SOCKET))
                os.chmod(SOCKET, 0o600)
                server.listen(8)
                server.settimeout(0.1)
                print(f"{config.asr_backend} loaded. Ready; microphone off.", flush=True)
                if recording:
                    handle("start", {})
                while not exiting:
                    while not commands.empty():
                        handle(commands.get_nowait(), {})
                    if exiting:
                        break
                    try:
                        client, _ = server.accept()
                    except socket.timeout:
                        continue
                    with client:
                        client.settimeout(2)
                        try:
                            with client.makefile("rb") as stream:
                                data = json.loads(stream.readline(4096))
                            response = handle(data["command"], data)
                        except Exception as error:
                            response = {"ok": False, "error": str(error)}
                        try:
                            client.sendall(json.dumps(response).encode() + b"\n")
                        except (BrokenPipeError, ConnectionResetError):
                            pass
        finally:
            try:
                if session:
                    session.stop()
            finally:
                backend.close()
                SOCKET.unlink(missing_ok=True)
                for sig, handler in old_handlers.items():
                    signal.signal(sig, handler)


def run(config):
    args = config.args
    if args.serve or not config.toggle_mode and not (args.quit or args.status or args.stop):
        serve(config, recording=not args.serve)
        return
    command = "quit" if args.quit else "status" if args.status else "stop" if args.stop else "start" if args.start else "toggle"
    settings = {"backend": config.asr_backend, "model": config.model_name, "language": config.language,
                "device": config.device, "output_mode": config.output_mode}
    try:
        response = request(command, settings)
    except (FileNotFoundError, ConnectionRefusedError):
        if command in ("quit", "status", "stop"):
            print("Whisper Dictate is not running.")
            return
        RUNTIME.mkdir(parents=True, exist_ok=True, mode=0o700)
        flags = ["--serve", "--backend", config.asr_backend, "--output-mode", config.output_mode,
                 "--model", config.model_name, "--language", config.language, "--device", config.device]
        if not config.sound_alerts:
            flags.append("--no-alerts")
        with LOG.open("a") as log:
            process = subprocess.Popen([sys.executable, "-u", str(PROJECT_DIR / "whisper_dictate.py"), *flags],
                cwd=PROJECT_DIR, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        deadline = time.monotonic() + 60
        while True:
            try:
                response = request(command, settings)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"Background startup failed or timed out; see {LOG}")
                time.sleep(0.1)
    if not response["ok"]:
        raise RuntimeError(response["error"])
    print(f"{response['backend']}: {response['state']} ({response['output_mode']})")
    if response.get("error"):
        print(response["error"], file=sys.stderr)
