"""Downloads models with progress.

python models.py                 what every installation needs
python models.py install es      an extra language, or "voz" for the spoken translation
python models.py remove es
"""
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import langs

KEEP = ["*.json", "*.txt", "*.model", "*.spm", "*.safetensors", "*.jinja"]


def say(text):
    print(text, flush=True)


def folder(repo):
    return langs.HF / "hub" / ("models--" + repo.replace("/", "--"))


def clean():
    """Remove models no pack uses any more: they take gigabytes."""
    packs = ["base"] + [p for p in langs.EXTRA + ["voz"] if langs.mark(p).exists()]
    wanted = {folder(r).name for p in packs for r in langs.repos(p)}
    for d in (langs.HF / "hub").glob("models--*"):
        if d.name not in wanted:
            say(f"removing {d.name}")
            shutil.rmtree(d, ignore_errors=True)


def fetch(repos):
    import fnmatch
    from huggingface_hub import HfApi, snapshot_download
    for n, repo in enumerate(repos, 1):
        say(f"@@modelo {n}/{len(repos)}")
        files = {s.rfilename: s.size or 0 for s in HfApi().model_info(repo, files_metadata=True).siblings}
        # Older repos have no safetensors; only then take the PyTorch weights.
        keep = KEEP if any(f.endswith(".safetensors") for f in files) else KEEP + ["pytorch_model.bin"]
        total = sum(v for f, v in files.items() if any(fnmatch.fnmatch(f, k) for k in keep))
        name, done = repo.split("/")[1], threading.Event()
        say(f"{name}: {total / 1e6:.0f} MB")

        def watch():
            last = -1
            while not done.wait(1):
                try:
                    have = sum(f.stat().st_size for f in (folder(repo) / "blobs").glob("*"))
                except OSError:
                    continue  # a file was renamed while we looked
                pct = min(99, int(100 * have / total)) if total else 0
                if pct != last:
                    last = pct
                    say(f"{name}: {have / 1e6:.0f} / {total / 1e6:.0f} MB ({pct}%)")
        threading.Thread(target=watch, daemon=True).start()
        try:
            snapshot_download(repo, allow_patterns=keep)
        finally:
            done.set()
        say(f"{name}: ok")


def pip(*args):
    root = Path(__file__).resolve().parent.parent
    uv = root / "ferramentas/uv.exe"
    cmd = [str(uv), "pip", "install", "--python", sys.executable] if uv.exists() else [sys.executable, "-m", "pip", "install"]
    env = dict(os.environ, UV_CACHE_DIR=str(root / "ferramentas/uv"))
    p = subprocess.Popen(cmd + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env)
    for line in p.stdout:
        say(line.rstrip())
    if p.wait():
        raise SystemExit(1)
    shutil.rmtree(root / "ferramentas/uv", ignore_errors=True)


def install(pack):
    if pack == "voz":
        say("sopro, torchaudio, num2words")
        # --no-deps keeps the graphics-card build of PyTorch that is already here.
        from pick_torch import audio_args
        pip("--no-deps", "sopro==2.2.0", *audio_args(), "soundfile", "num2words", "docopt", "cffi", "pycparser")
    fetch(langs.repos(pack))
    langs.mark(pack).write_text("ok")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2] in langs.EXTRA + ["voz"]:
        if sys.argv[1] == "install":
            install(sys.argv[2])
        else:
            langs.mark(sys.argv[2]).unlink(missing_ok=True)
            clean()
        say("@@ok")
    elif len(sys.argv) == 1:
        clean()
        fetch(langs.repos("base"))
    else:
        raise SystemExit(2)
