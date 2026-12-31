"""One microphone session, with recognition and insertion on separate workers."""
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from .output import TextOutput


def play_sound(config, stopping=False):
    if not config.sound_alerts:
        return
    name = "complete.oga" if stopping else "audio-volume-change.oga"
    path = Path("/usr/share/sounds/freedesktop/stereo") / name
    player = shutil.which("paplay") or shutil.which("pw-play") or shutil.which("aplay")
    if player and path.exists():
        subprocess.Popen([player, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class RecordingSession:
    def __init__(self, backend, config, request_stop):
        self.backend, self.config, self.request_stop = backend, config, request_stop
        self.audio = queue.Queue(maxsize=100)  # Four seconds at 40 ms per callback.
        self.events = queue.Queue(maxsize=128)
        self.output_ready = threading.Event()
        self.output_failed = threading.Event()
        self.error = None
        self.stream = self.listener = self.recognizer = None
        self.worker = self.writer = None
        self.output_mode = "final"

    def fail(self, error):
        if self.error is None:
            self.error = str(error)
            print(f"Dictation stopped: {error}", file=sys.stderr, flush=True)
            self.request_stop()

    def emit(self, events):
        if events:
            while not self.output_failed.is_set():
                try:
                    self.events.put(events, timeout=0.1)
                    return
                except queue.Full:
                    continue
            raise RuntimeError("Text insertion failed")

    def write_loop(self):
        output = None
        try:
            output = TextOutput(self.config, self.backend.supports_live)
            self.output_mode = output.mode
            self.output_ready.set()
            while True:
                events = self.events.get()
                if events is None:
                    break
                finished = False
                for _ in range(self.events.qsize()):
                    pending = self.events.get_nowait()
                    if pending is None:
                        finished = True
                        break
                    events.extend(pending)
                output.consume(events)
                self.output_mode = output.mode
                if finished:
                    break
        except Exception as error:
            self.output_failed.set()
            self.fail(error)
        finally:
            self.output_ready.set()
            if output:
                output.close()

    def recognize_loop(self):
        try:
            while True:
                chunk = self.audio.get()
                if chunk is None:
                    break
                self.emit(self.recognizer.push(chunk))
            self.emit(self.recognizer.finish())
        except Exception as error:
            self.fail(error)
        finally:
            try:
                self.recognizer.close()
            finally:
                while self.writer.is_alive():
                    try:
                        self.events.put(None, timeout=0.1)
                        break
                    except queue.Full:
                        continue

    def start(self):
        import sounddevice as sd
        self.recognizer = self.backend.new_session()
        self.writer = threading.Thread(target=self.write_loop, name="text-output")
        self.writer.start()
        self.output_ready.wait()
        if self.error:
            self.recognizer.close()
            self.writer.join()
            raise RuntimeError(self.error)
        self.worker = threading.Thread(target=self.recognize_loop, name="recognition")
        self.worker.start()

        def callback(indata, frames, timing, status):
            try:
                if status.input_overflow:
                    raise RuntimeError("Microphone overflow; audio was lost")
                self.audio.put_nowait(indata[:, 0].copy())
            except (queue.Full, RuntimeError) as error:
                self.fail(error if str(error) else "Recognition cannot keep up with the microphone")
                raise sd.CallbackAbort

        try:
            device = self.config.audio_device
            device = int(device) if device is not None and device.isdigit() else device
            self.stream = sd.InputStream(samplerate=self.config.sample_rate, channels=1, dtype="float32",
                blocksize=640, device=device, callback=callback)
            self.stream.start()
            try:
                from pynput import keyboard
                self.listener = keyboard.Listener(on_press=lambda key: self.request_stop() if key == keyboard.Key.esc else None)
                self.listener.start()
            except Exception as error:
                self.listener = None
                print(f"ESC listener unavailable ({error}); use the shortcut to stop.", file=sys.stderr, flush=True)
            play_sound(self.config)
        except Exception:
            self.stop()
            raise

    def stop(self):
        if self.stream:
            try:
                self.stream.stop()
            except Exception as error:
                self.fail(error)
            finally:
                try:
                    self.stream.close()
                except Exception as error:
                    self.fail(error)
                self.stream = None
        if self.listener:
            self.listener.stop()
            self.listener.join(timeout=1)
            self.listener = None
        if self.worker:
            while self.worker.is_alive():
                try:
                    self.audio.put(None, timeout=0.1)
                    break
                except queue.Full:
                    continue
            self.worker.join()
        if self.writer:
            self.writer.join()
        play_sound(self.config, stopping=True)
