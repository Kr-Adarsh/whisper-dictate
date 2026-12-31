"""Replay one recording at microphone speed, without desktop input or output."""
import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import queue
import re
import statistics
import subprocess
import sys
import threading
import time

import numpy as np

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from config import Config
from dictation.backends import load_backend
from dictation.output import Transcript


def word_error_rate(reference, hypothesis, ignore_disfluencies=False):
    def words(text):
        if ignore_disfluencies:
            text = re.sub(r"\b\w+-(?=\s|$)", "", text)
        tokens = re.findall(r"[^\W_]+(?:'[^\W_]+)*", text.lower().replace("’", "'"))
        if not ignore_disfluencies:
            return tokens
        cleaned = []
        for word in tokens:
            if word not in ("uh", "um") and (not cleaned or cleaned[-1] != word):
                cleaned.append(word)
        return cleaned

    expected, actual = words(reference), words(hypothesis)
    if not expected:
        raise ValueError("The reference contains no words")
    previous = list(range(len(actual) + 1))
    for index, word in enumerate(expected, 1):
        current = [index]
        for offset, candidate in enumerate(actual, 1):
            current.append(min(current[-1] + 1, previous[offset] + 1,
                               previous[offset - 1] + (word != candidate)))
        previous = current
    return {"errors": previous[-1], "reference_words": len(expected), "wer_percent": 100 * previous[-1] / len(expected)}


def read_audio(path):
    decoded = subprocess.run([
        "ffmpeg", "-v", "error", "-i", str(path.resolve()), "-f", "f32le",
        "-ac", "1", "-ar", "16000", "pipe:1",
    ], check=True, capture_output=True)
    audio = np.frombuffer(decoded.stdout, dtype="<f4").copy()
    if not audio.size:
        raise ValueError("The recording contains no audio")
    return audio


def replay(backend, audio):
    session = backend.new_session()
    chunks = queue.Queue(maxsize=100)
    stopped = threading.Event()
    transcript = Transcript()
    events, errors = [], []
    processing = 0.0
    high_water = 0
    delivered = 0
    start = time.monotonic()

    def consume():
        nonlocal processing
        try:
            while True:
                chunk = chunks.get()
                before = time.monotonic()
                batch = session.finish() if chunk is None else session.push(chunk)
                now = time.monotonic()
                processing += now - before
                transcript.update(batch)
                events.extend({"at_s": now - start, "on_stop": chunk is None, **event} for event in batch)
                if chunk is None:
                    break
        except Exception as error:
            errors.append(str(error))
            stopped.set()

    worker = threading.Thread(target=consume, name="benchmark-recognition")
    worker.start()
    try:
        for offset in range(0, len(audio), 640):
            chunk = audio[offset:offset + 640]
            due = start + (offset + len(chunk)) / 16000
            if stopped.wait(max(0, due - time.monotonic())):
                break
            try:
                chunks.put_nowait(chunk)
                delivered += len(chunk)
                high_water = max(high_water, chunks.qsize())
            except queue.Full:
                errors.append("Four-second audio queue overflowed; this run cannot keep up in real time")
                break
    finally:
        capture_ended = time.monotonic()
        while worker.is_alive():
            try:
                chunks.put(None, timeout=0.1)
                break
            except queue.Full:
                continue
        worker.join()
        finished = time.monotonic()
        session.close()
    first = lambda kind: next((e["at_s"] for e in events if e["type"] == kind and e["text"].strip()), None)
    return {
        "error": "; ".join(errors) or None,
        "delivered_audio_s": delivered / 16000,
        "first_partial_s": first("partial"),
        "first_commit_s": first("commit"),
        "stop_drain_s": finished - capture_ended,
        "processing_s": processing,
        "max_queued_audio_s": high_water * 0.04,
        "transcript": transcript.committed.strip(),
        "unfinished_text": transcript.partial,
        "events": events,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--backend", required=True, choices=("whisper", "tinyasr"))
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--reference", type=Path, help="Exact spoken transcript for word error rates")
    parser.add_argument("--report", type=Path, required=True, help="Private JSON report, including transcripts")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    if args.report.exists():
        parser.error("Report already exists; choose a new path")
    args.report.parent.mkdir(parents=True, exist_ok=True)

    audio = read_audio(args.audio)
    reference = args.reference.read_text() if args.reference else None
    settings = Config()
    settings.asr_backend = args.backend
    settings.language = settings.tiny_lang if args.backend == "tinyasr" else settings.whisp_lang
    metadata = {
        "backend": args.backend,
        "audio_sha256": hashlib.sha256(args.audio.read_bytes()).hexdigest(),
        "pcm_sha256": hashlib.sha256(audio.tobytes()).hexdigest(),
        "duration_s": len(audio) / 16000,
        "platform": platform.platform(),
        "python": sys.version,
        "numpy": version("numpy"),
        "cpu": next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                     if line.startswith("model name")), platform.processor()),
        "load_at_start": os.getloadavg(),
        "settings": {key: str(value) if isinstance(value, Path) else value for key, value in vars(settings).items()},
        "method": "16 kHz mono; 640-sample callbacks at 1x; four-second queue; no desktop output; EOF flush",
        "reference": reference,
        "scoring_policy": "Case/punctuation ignored; adjusted WER also removes uh/um, cut-off fragments and consecutive repeated words",
        "runs": [],
    }
    backend = load_backend(settings)
    try:
        if args.backend == "whisper":
            import torch
            metadata["versions"] = {name: version(name) for name in ("torch", "faster-whisper", "ctranslate2")}
            metadata["torch_threads"] = torch.get_num_threads()
            metadata["effective_device"] = backend.model.model.device
            metadata["effective_compute_type"] = backend.model.model.compute_type
        else:
            metadata["tinyasr_revision"] = json.loads((PROJECT / "scripts/tinyasr.lock.json").read_text())["revision"]
        print("Warming recognition on the first eight seconds (excluded from results)...", flush=True)
        warmup = backend.new_session()
        try:
            for offset in range(0, min(len(audio), 8 * 16000), 640):
                warmup.push(audio[offset:offset + 640])
            warmup.finish()
        finally:
            warmup.close()
        for run in range(args.runs):
            print(f"{args.backend}: real-time replay {run + 1}/{args.runs} ({len(audio) / 16000:.1f}s)", flush=True)
            result = replay(backend, audio)
            if reference and not result["error"]:
                result["wer"] = word_error_rate(reference, result["transcript"])
                result["wer_without_disfluencies"] = word_error_rate(reference, result["transcript"], True)
            metadata["runs"].append(result)
            args.report.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n")
            print(json.dumps({key: result[key] for key in ("first_partial_s", "first_commit_s", "stop_drain_s", "max_queued_audio_s", "error")}), flush=True)
        successful = [run for run in metadata["runs"] if not run["error"]]
        print(f"Completed: {len(successful)}/{args.runs} runs")
        for metric in ("first_partial_s", "first_commit_s", "stop_drain_s"):
            values = [run[metric] for run in successful if run[metric] is not None]
            print(f"Median {metric}: {statistics.median(values):.3f}s" if values else f"{metric}: unavailable")
        print(f"Report: {args.report}")
        return 0 if len(successful) == args.runs else 1
    finally:
        backend.close()


if __name__ == "__main__":
    sys.exit(main())
