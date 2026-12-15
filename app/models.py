"""Model names, and the first download with progress (run as: python models.py)."""
from pathlib import Path

SPEECH = "nvidia/nemotron-3.5-asr-streaming-0.6b"
TRANSLATE = {
    ("en", "pt"): ("Helsinki-NLP/opus-mt-tc-big-en-pt", ">>por<< "),  # por = European Portuguese
    ("pt", "en"): ("Helsinki-NLP/opus-mt-tc-bible-big-roa-en", ""),
}
# The speech repo also carries NeMo and GGUF copies that are not used here.
KEEP = ["*.json", "*.txt", "*.model", "*.spm", "*.safetensors", "*.jinja"]


def clean(repos):
    """Remove models from earlier versions: they take gigabytes."""
    import shutil
    from huggingface_hub.constants import HF_HUB_CACHE
    for d in Path(HF_HUB_CACHE).glob("models--*"):
        if d.name not in {"models--" + r.replace("/", "--") for r in repos}:
            print("removing", d.name, flush=True)
            shutil.rmtree(d, ignore_errors=True)


def fetch():
    from huggingface_hub import HfApi, snapshot_download
    repos = [SPEECH] + [r for r, _ in TRANSLATE.values()]
    clean(repos)
    for n, repo in enumerate(repos, 1):
        print(f"@@modelo {n}/{len(repos)}", flush=True)
        files = HfApi().list_repo_files(repo)
        # Older repos have no safetensors; only then take the PyTorch weights.
        keep = KEEP if any(f.endswith(".safetensors") for f in files) else KEEP + ["pytorch_model.bin"]
        snapshot_download(repo, allow_patterns=keep)


if __name__ == "__main__":
    fetch()
