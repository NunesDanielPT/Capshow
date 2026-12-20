"""Spoken translation, in its own process so captions never wait for it.

stdin : one JSON object per line: {id, text, lang, speed}
stdout: frames of [type 1 byte][length uint32 LE][payload]; 'J' = JSON, 'A' = float32 mono audio
"""
import json
import os
import re
import struct
import sys
from pathlib import Path

import numpy as np

OUT = os.fdopen(os.dup(1), "wb", buffering=0)
os.dup2(2, 1)
RATE = 24000


def send(kind, body):
    data = struct.pack("<cI", kind, len(body)) + body
    while data:
        data = data[OUT.write(data):]


def tell(**m):
    send(b"J", json.dumps(m, ensure_ascii=False).encode())


def speakable(text, lang):
    """The voice reads words, not digits or symbols."""
    from num2words import num2words

    def number(m):
        raw = m[0]
        try:
            whole = raw.replace(" ", "").replace("\u00a0", "")
            if lang == "en":
                whole = whole.replace(",", "")
            else:
                whole = re.sub(r"\.(?=\d{3}(\D|$))", "", whole).replace(",", ".")
            value = float(whole) if "." in whole else int(whole)
            return num2words(value, lang=lang)
        except (ValueError, NotImplementedError, OverflowError):
            return raw
    signs = {"pt": {"%": " por cento", "€": " euros", "$": " dólares", "&": " e "}, "en": {"%": " percent", "€": " euros", "$": " dollars", "&": " and "},
             "fr": {"%": " pour cent", "€": " euros", "$": " dollars", "&": " et "}, "de": {"%": " Prozent", "€": " Euro", "$": " Dollar", "&": " und "}}[lang]
    text = re.sub(r"([€$])\s?(\d[\d.,]*\d|\d)", r"\2\1", text)  # the sign is read after the number
    text = re.sub(r"\d+(?:[ .,]\d+)*", number, text)
    for a, b in signs.items():
        text = text.replace(a, b)
    return " ".join(text.split())


class Faster:
    """Speeds speech up a little without changing its pitch."""

    def __init__(self, speed):
        import av
        self.av, self.graph = av, None
        if speed > 1.01:
            g = self.graph = av.filter.Graph()
            a = g.add_abuffer(sample_rate=RATE, format="flt", layout="mono")
            b, c = g.add("atempo", f"{speed:.2f}"), g.add("abuffersink")
            a.link_to(b)
            b.link_to(c)
            g.configure()
            self.pts = 0

    def _pull(self):
        out = []
        while True:
            try:
                out.append(self.graph.pull().to_ndarray().reshape(-1))
            except (self.av.error.BlockingIOError, self.av.error.EOFError):
                return np.concatenate(out) if out else np.zeros(0, np.float32)

    def push(self, x):
        if not self.graph:
            return x
        f = self.av.AudioFrame.from_ndarray(x.reshape(1, -1), format="flt", layout="mono")
        f.sample_rate, f.pts, self.pts = RATE, self.pts, self.pts + len(x)
        self.graph.push(f)
        return self._pull()

    def end(self):
        if not self.graph:
            return np.zeros(0, np.float32)
        self.graph.push(None)
        return self._pull()


def main(voice):
    import torch
    from sopro import SoproTTS
    from langs import VOICE_MODEL
    from device import pick

    def start(dev):
        tts = SoproTTS.from_pretrained(VOICE_MODEL, device=dev)
        ref = tts.prepare_reference(ref_audio_path=str(Path(__file__).resolve().parent / "voices" / f"{voice}.wav"), stream=True)
        for _ in tts.stream("Olá.", ref=ref, lang="pt"):  # compile GPU kernels now, not on air
            pass
        return tts, ref
    dev = pick()[0]
    try:
        tts, ref = start(dev)
    except Exception:
        if dev == "cpu":
            raise
        print("voice: the graphics card failed, using the processor", file=sys.stderr, flush=True)
        tts, ref = start("cpu")
    assert tts.sample_rate == RATE
    tell(k="ready")
    for line in sys.stdin:
        m = json.loads(line)
        try:
            fast = Faster(m.get("speed", 1))
            for chunk in tts.stream(speakable(m["text"], m["lang"]), ref=ref, lang=m["lang"]):
                a = fast.push(chunk.detach().float().cpu().numpy().reshape(-1).astype(np.float32))
                if len(a):
                    send(b"A", a.astype(np.float32).tobytes())
            a = np.concatenate([fast.end(), np.zeros(RATE // 5, np.float32)])  # a short breath between phrases
            send(b"A", a.astype(np.float32).tobytes())
        except Exception as e:
            print("voice:", repr(e), file=sys.stderr, flush=True)
        tell(k="done", id=m["id"])


def fake():
    tell(k="ready")
    for line in sys.stdin:
        m = json.loads(line)
        t = np.arange(RATE // 2) / RATE
        send(b"A", (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32).tobytes())
        tell(k="done", id=m["id"])


if __name__ == "__main__":
    fake() if os.environ.get("CAPSHOW_FAKE") else main(sys.argv[1])
