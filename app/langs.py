"""Languages, the models each one needs, and what is installed."""
import os
from pathlib import Path

HF = Path(os.environ.get("HF_HOME") or Path.home() / ".cache/huggingface")
SPEECH = "nvidia/nemotron-3.5-asr-streaming-0.6b"
VOICE_MODEL = "samuel-vitorino/sopro-v2-turbo"
_H = "Helsinki-NLP/opus-mt-"
ROMANCE = (_H + "tc-bible-big-roa-en", "")  # Portuguese, Spanish, French, Italian, Romanian to English
BASE = ("pt", "en")
TAG = dict(pt="pt-PT", en="en-US", es="es-ES", fr="fr-FR", de="de-DE", it="it-IT", nl="nl-NL", pl="pl-PL", ro="ro-RO", sv="sv-SE", uk="uk-UA", ru="ru-RU")
# (from, to): (model, prefix). Everything else goes through English.
MODELS = {
    ("en", "pt"): (_H + "tc-big-en-pt", ">>por<< "),  # por = European Portuguese
    ("pt", "en"): ROMANCE,
    ("en", "es"): (_H + "tc-big-en-es", ""), ("es", "en"): ROMANCE,
    ("en", "fr"): (_H + "tc-big-en-fr", ""), ("fr", "en"): ROMANCE,
    ("en", "it"): (_H + "tc-big-en-it", ""), ("it", "en"): ROMANCE,
    ("en", "ro"): (_H + "tc-big-en-ro", ""), ("ro", "en"): ROMANCE,
    ("en", "de"): (_H + "en-de", ""), ("de", "en"): (_H + "de-en", ""),
    ("en", "nl"): (_H + "en-nl", ""), ("nl", "en"): (_H + "nl-en", ""),
    ("en", "sv"): (_H + "en-sv", ""), ("sv", "en"): (_H + "sv-en", ""),
    ("en", "uk"): (_H + "en-uk", ""), ("uk", "en"): (_H + "uk-en", ""),
    ("en", "ru"): (_H + "en-ru", ""), ("ru", "en"): (_H + "ru-en", ""),
    ("en", "pl"): (_H + "tc-bible-big-deu_eng_fra_por_spa-sla", ">>pol<< "), ("pl", "en"): (_H + "pl-en", ""),
}
SPOKEN = ("pt", "en", "fr", "de")  # languages the synthetic voice can read
EXTRA = [c for c in TAG if c not in BASE]


def route(src, dst):
    if src == dst:
        return []
    return [(src, dst)] if (src, dst) in MODELS else [(src, "en"), ("en", dst)]


def repos(pack):
    if pack == "voz":
        return [VOICE_MODEL]
    if pack == "base":
        return [SPEECH] + sorted({MODELS[p][0] for p in (("en", "pt"), ("pt", "en"))})
    return sorted({MODELS["en", pack][0], MODELS[pack, "en"][0]} - set(repos("base")))


def mark(pack):
    return HF / f"pack-{pack}.ok"


def installed():
    return list(BASE) + [c for c in EXTRA if mark(c).exists()]


def voice_ready():
    return mark("voz").exists()
