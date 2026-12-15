"""Fails if an engine crashed or its text is far from what was said."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
from make_audio import TEXT  # noqa: E402
from metrics import clean, wer  # noqa: E402

bad = False
for clip in json.loads((ROOT / "resultados/dados.json").read_text(encoding="utf-8"))["results"]:
    truth = TEXT[clip["lang"]][1].split()
    print(f"{clip['lang']} reference draft: {wer(truth, clip['draft'].split()):.1f}% | {clip['draft']}")
    for r in clip["runs"]:
        text = " ".join(w[0] for w in r.get("words", []))
        rate = wer(truth, text.split()) if text else 100.0
        bad |= "error" in r or rate > 35 or clean(text.split())[:1] != clean(truth)[:1]
        print(f"{clip['lang']} {r['engine']} {r['mode']}: {rate:.1f}% {r.get('error', '')} | {text}")
sys.exit(bad)
