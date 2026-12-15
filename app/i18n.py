"""Interface language. Portuguese is the source text; ui/en.json holds the English."""
import json
from pathlib import Path

TABLE = json.loads((Path(__file__).resolve().parent / "ui/en.json").read_text(encoding="utf-8"))
current = ["pt"]


def tr(text, **kw):
    if current[0] == "en":
        text = TABLE.get(text, text)
    return text.format(**kw) if kw else text
