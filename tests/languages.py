"""Downloads every extra language the way the app does and translates both ways."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import langs  # noqa: E402
import models  # noqa: E402
from worker import load_marian  # noqa: E402

models.fetch(langs.repos("base"))
bad, cache = [], {}
for code in langs.EXTRA:
    models.fetch(langs.repos(code))
    text = {"pt": "Depois da pausa para o almoço, teremos uma conversa com os nossos convidados."}
    for a, b in (("pt", code), (code, "pt")):
        out = text[a]
        for pair in langs.route(a, b):
            cache[pair] = cache.get(pair) or load_marian(*pair)
            out = cache[pair](out)
        text[b if b != "pt" else "back"] = out
    print(f"RESULT {code}: {text[code]}  ->  {text['back']}", flush=True)
    bad += [code] * ("convidados" not in text["back"] or "almoço" not in text["back"])
    for pair in [p for p in cache if code in p]:
        del cache[pair]
print("RESULT to check by eye:", bad)
