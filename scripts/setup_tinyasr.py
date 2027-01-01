#!/usr/bin/env python3
"""Download pinned TinyASR sources/models and build a local shared library."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
DEST = LOCAL / "tinyasr"


def fetch(url, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as out:
            shutil.copyfileobj(response, out)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def blob_hash(path):
    data = path.read_bytes()
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def ensure_file(item, revision):
    target = DEST / "source" / item["path"]
    if not target.exists() or blob_hash(target) != item["sha"]:
        print(f"Downloading {item['path']}", flush=True)
        fetch(f"https://raw.githubusercontent.com/dkaraush/tinyasr/{revision}/{item['path']}", target)
    if blob_hash(target) != item["sha"]:
        raise RuntimeError(f"Integrity check failed: {item['path']}")
    return target


def rust_environment(install):
    env = os.environ.copy()
    cargo = shutil.which("cargo")
    if not cargo:
        env["CARGO_HOME"] = str(LOCAL / "cargo")
        env["RUSTUP_HOME"] = str(LOCAL / "rustup")
        cargo = str(LOCAL / "cargo" / "bin" / "cargo")
        if not Path(cargo).exists():
            if not install:
                raise RuntimeError("Rust/Cargo is required. Re-run with --install-rust for a project-local toolchain.")
            machine = {"x86_64": "x86_64", "aarch64": "aarch64"}.get(platform.machine())
            if not machine or platform.system() != "Linux":
                raise RuntimeError("Install Rust/Cargo for this platform first.")
            bootstrap = LOCAL / "rustup-init"
            fetch(f"https://static.rust-lang.org/rustup/dist/{machine}-unknown-linux-gnu/rustup-init", bootstrap)
            bootstrap.chmod(0o755)
            subprocess.run([str(bootstrap), "-y", "--no-modify-path", "--profile", "minimal", "--default-toolchain", "stable"], env=env, check=True)
            bootstrap.unlink()
    env["PATH"] = str(Path(cargo).parent) + os.pathsep + env.get("PATH", "")
    return cargo, env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-rust", action="store_true", help="Install Rust inside .local/ if Cargo is missing")
    parser.add_argument("--model-pack", default="en-ru-uk", help="Pinned language pack name, e.g. en-ru-uk or hi-mr-ur")
    args = parser.parse_args()
    lock = json.loads(Path(__file__).with_name("tinyasr.lock.json").read_text())
    by_path = {item["path"]: item for item in lock["files"]}
    pack = f"models/{args.model_pack}.tzf.gz"
    if pack not in by_path:
        parser.error("Unknown pack. Available: " + ", ".join(p.removeprefix("models/").removesuffix(".tzf.gz") for p in by_path if p.endswith(".tzf.gz")))
    cargo, env = rust_environment(args.install_rust)
    sources = [item for item in lock["files"] if not item["path"].startswith("models/")]
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda item: ensure_file(item, lock["revision"]), sources))
    for name in (pack, "models/silero_vad.onnx.gz"):
        compressed = ensure_file(by_path[name], lock["revision"])
        target = DEST / "models" / compressed.stem
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".part")
        with gzip.open(compressed, "rb") as source, temporary.open("wb") as out:
            shutil.copyfileobj(source, out)
        temporary.replace(target)
    manifest = DEST / "source" / "Cargo.toml"
    patch = ["patch", "--batch", "-p1", "-i", str(Path(__file__).with_name("tinyasr-pause.patch").resolve())]
    subprocess.run(patch, cwd=manifest.parent, check=True)
    try:
        subprocess.run([cargo, "rustc", "--lib", "--crate-type", "cdylib", "--offline", "--release", "--features", "c-api"], cwd=manifest.parent, env=env, check=True)
    finally:
        subprocess.run(patch + ["--reverse"], cwd=manifest.parent, check=True)
    library = DEST / "libtinyasr.so.part"
    shutil.copy2(manifest.parent / "target" / "release" / "libtinyasr.so", library)
    library.replace(DEST / "libtinyasr.so")
    (DEST / "revision").write_text(lock["revision"] + "\n")
    print(f"\nReady: {DEST / 'libtinyasr.so'}\nModel: {DEST / 'models' / Path(pack).stem}\nAPI version: {lock['api_version']}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"TinyASR setup failed: {error}", file=sys.stderr)
        sys.exit(1)
