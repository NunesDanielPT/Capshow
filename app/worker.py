"""Speech worker: own process, so a crash never takes the outputs down.

stdin : frames of [type 1 byte][length uint32 LE][payload]
        'A' = float32 mono 16 kHz audio, 'C' = JSON control
stdout: one JSON object per line
"""
import collections
import json
import os
import queue
import re
import struct
import sys
import threading
import time

import numpy as np

from langs import TAG, route

SR = 16000
# Keep the protocol on a private handle: libraries may print to stdout.
PROTO = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)
_lock = threading.Lock()


def send(**msg):
    with _lock:
        PROTO.write(json.dumps(msg, ensure_ascii=False) + "\n")
        PROTO.flush()


class Feed:
    """Audio received so far, addressed by absolute sample number."""

    def __init__(self):
        self.cond = threading.Condition()
        self.parts, self.base, self.total = collections.deque(), 0, 0
        self.live, self.epoch = False, 0

    def push(self, a):
        with self.cond:
            if self.live:
                self.parts.append(a)
                self.total += len(a)
                self.cond.notify_all()

    def start(self):
        with self.cond:
            self.parts.clear()
            self.base = self.total = 0
            self.live = True
            self.epoch += 1
            self.cond.notify_all()

    def stop(self):
        with self.cond:
            self.live = False
            self.cond.notify_all()

    def wait(self, end, stop):
        """True when samples up to `end` exist; False if stopped first."""
        with self.cond:
            while self.total < end:
                if not self.live or stop():
                    return False
                self.cond.wait(0.1)
            return True

    def get(self, a, b):
        """Samples [a, b); anything that does not exist yet is silence."""
        out = np.zeros(b - a, np.float32)
        with self.cond:
            while self.parts and self.base + len(self.parts[0]) <= a - SR:
                self.base += len(self.parts.popleft())
            pos = self.base
            for p in self.parts:
                lo, hi = max(a, pos), min(b, pos + len(p))
                if lo < hi:
                    out[lo - a:hi - a] = p[lo - pos:hi - pos]
                pos += len(p)
        return out


class Segmenter:
    """Groups words into phrases: what gets stored, timed and translated."""

    def __init__(self, on_phrase):
        self.on_phrase, self.next_id, self.terms, self.lang = on_phrase, 1, [], "pt"
        self.text, self.t0, self.t1, self.last = "", 0.0, 0.0, 0.0

    def set_terms(self, terms):
        self.terms = [(re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, a.split())) + r"(?!\w)", re.I), b)
                      for a, b in terms if a.strip()]

    def fixed(self):
        out = self.text.strip()
        for rx, good in self.terms:
            out = rx.sub(lambda _: good, out)
        return out

    def add(self, piece, t, lag):
        for part in re.findall(r"\s+|\S+", piece):
            if part.isspace():
                done = self.text.strip()
                n = len(done.split())
                if (n >= 3 and done[-1:] in ".?!") or (n >= 14 and done[-1:] in ",;:") or n >= 24:
                    self.close()
                if self.text:
                    self.text += " "
            else:
                if not self.text.strip():
                    if not re.search(r"\w", part):
                        continue  # full stop that came after the phrase was closed
                    self.t0 = max(0.0, t - lag)
                self.text += part
                self.t1 = self.last = t
        if self.text.strip():
            send(k="live", id=self.next_id, t0=round(self.t0, 2), text=self.fixed())

    def quiet(self, t):
        if self.text.strip() and t - self.last > 1.6:
            # The model writes the full stop only when the next word arrives. Do not wait for it.
            if self.text.strip()[-1].isalnum():
                self.text = self.text.rstrip() + "."
            self.close()

    def close(self):
        text = self.fixed()
        if text:
            send(k="phrase", id=self.next_id, t0=round(self.t0, 2), t1=round(max(self.t1, self.t0 + 0.5), 2), text=text, lang=self.lang)
            self.on_phrase(self.next_id, text)
            self.next_id += 1
        self.text = ""


class Translator(threading.Thread):
    def __init__(self, load):
        super().__init__(daemon=True)
        self.jobs, self.load, self.models = queue.Queue(), load, {}

    def run(self):
        while True:
            pid, text, src, dst = self.jobs.get()
            try:
                steps = route(src, dst)
                if pid is None:
                    # Languages that are no longer in use give their GPU memory back.
                    for pair in [p for p in self.models if p not in steps and p not in (("pt", "en"), ("en", "pt"))]:
                        del self.models[pair]
                for pair in steps:
                    if pair not in self.models:
                        self.models[pair] = self.load(*pair)
                    text = self.models[pair](text) if text else ""
                if pid is not None:
                    send(k="translation", id=pid, text=text, lang=dst)
            except Exception as e:
                send(k="warn", text="A tradução falhou. Vê se a língua está descarregada nas Definições.")
                print("translation:", repr(e), file=sys.stderr, flush=True)


def load_marian(src, dst):
    import torch
    from transformers import AutoTokenizer, MarianMTModel
    from langs import MODELS
    from ptpt import european
    repo, prefix = MODELS[src, dst]
    from device import dtype, pick
    dev = pick()[0]
    tok = AutoTokenizer.from_pretrained(repo)
    model = MarianMTModel.from_pretrained(repo, dtype=dtype(dev))
    model = model.to(dev).eval()

    def run(text):
        with torch.inference_mode():
            x = tok([prefix + text], return_tensors="pt", truncation=True, max_length=256).to(model.device)
            y = model.generate(**x, num_beams=3, max_new_tokens=min(300, x.input_ids.shape[1] * 2 + 20), max_length=None)
        out = tok.batch_decode(y, skip_special_tokens=True)[0].strip()
        return european(out) if dst == "pt" else out
    run("Olá.")  # compile GPU kernels now, not on air
    return run


class Pieces:
    """Streamer for generate(): token ids in, text pieces out, as soon as they exist."""
    BYTE, TAG = re.compile(r"<0x([0-9A-F]{2})>$"), re.compile(r"<[a-z]{2,3}-[A-Z]{2}>")

    def __init__(self, processor, emit):
        self.tok, self.emit, self.raw = processor.tokenizer, emit, b""
        self.skip = {processor.blank_token_id, processor.tokenizer.pad_token_id}

    def put(self, value):
        ids, text = [i for i in value.reshape(-1).tolist() if i not in self.skip], ""
        for token in self.tok.convert_ids_to_tokens(ids):
            byte = self.BYTE.match(token)
            if byte:
                self.raw += bytes([int(byte.group(1), 16)])
                try:
                    text, self.raw = text + self.raw.decode("utf-8"), b""
                except UnicodeDecodeError:
                    pass
            elif not self.TAG.fullmatch(token.strip("▁")):
                text += token.replace("▁", " ")
        if text:
            self.emit(text)

    def end(self):
        pass


class Speech:
    LOOKAHEAD = {"rapido": 6, "fiavel": 13}  # 0.56 s and 1.12 s of audio after each word
    SOFT, HARD = int(os.environ.get("CAPSHOW_RENEW", 240)) * SR, 480 * SR  # decoder state grows, so renew it: at a pause, or at worst after 8 min

    def __init__(self, model=None, processor=None):
        import torch
        self.torch = torch
        from device import dtype, pick
        dev = pick()[0]
        if model is None:
            from transformers import AutoModelForRNNT, AutoProcessor
            from langs import SPEECH
            processor = AutoProcessor.from_pretrained(SPEECH)
            model = AutoModelForRNNT.from_pretrained(SPEECH, dtype=dtype(dev))
        self.p, self.model = processor, model.to(dev).eval()
        if self.model.generation_config.decoder_start_token_id is None:
            self.model.generation_config.decoder_start_token_id = processor.blank_token_id

    def _mel(self, audio, first, lang):
        x = self.p(audio, sampling_rate=SR, is_streaming=True, is_first_audio_chunk=first,
                   language=TAG[lang], return_tensors="pt")
        return x.to(self.model.device, dtype=self.model.dtype)

    def session(self, feed, begin, lang, mode, seg, changed):
        """Transcribe from sample `begin`. Returns where the next session should start."""
        p = self.p
        p.set_num_lookahead_tokens(self.LOOKAHEAD[mode])
        hop, half = p.feature_extractor.hop_length, p.feature_extractor.n_fft // 2
        first_n, chunk_n = p.num_samples_first_audio_chunk, p.num_samples_per_audio_chunk
        lag = p.streaming_latency_ms / 1000
        state = {"end": begin, "t": 0.0}

        if not feed.wait(begin + first_n, changed):
            return begin, False
        first = self._mel(feed.get(begin, begin + first_n), True, lang)

        def chunks():
            state["end"] = begin + first_n
            state["t"] = state["end"] / SR
            yield first.input_features[:, :p.num_mel_frames_first_audio_chunk, :]
            frame, calm, flush = p.num_mel_frames_first_audio_chunk, 0, 0
            while True:
                a = begin + frame * hop - half
                b = a + chunk_n
                if not flush:
                    seg.quiet(state["t"])
                    late = feed.total - b
                    if late > 12 * SR:
                        send(k="warn", text="A placa gráfica não está a acompanhar. Saltei alguns segundos de áudio.")
                        state["jump"] = feed.total - SR
                    # A new decoder starts cleanly only when nobody is mid-word.
                    if (not feed.wait(b, changed) or late > 12 * SR or b - begin > self.HARD
                            or (b - begin > self.SOFT and calm >= 0.8 * SR)):
                        flush = 1
                        calm_cut = calm >= 0.8 * SR
                        state["end"] = min(feed.total, max(state["end"], a))
                        # Starting on silence helps the next decoder to catch its first word.
                        state["next"] = state["end"] - (SR // 2 if calm_cut else 0)
                if flush:
                    if flush > 1 + int(1.3 * SR / chunk_n) + 1:
                        return
                    flush += 1
                    audio = feed.get(a, b)
                    audio[max(0, state["end"] - a):] = 0  # later audio belongs to the next session
                else:
                    audio = feed.get(a, b)
                    calm = calm + chunk_n if np.sqrt(np.mean(audio ** 2)) < 0.004 else 0
                    state["end"], state["t"] = b, b / SR
                    send(k="lag", s=round(max(0, feed.total - b) / SR + lag, 2))
                yield self._mel(audio, False, lang).input_features
                frame += p.num_mel_frames_per_audio_chunk

        extra = {k: v for k, v in first.items() if k not in ("input_features", "attention_mask")}
        with self.torch.inference_mode():
            self.model.generate(input_features=chunks(), streamer=Pieces(p, lambda s: seg.add(s, state["t"], lag)), **extra)
        return state.get("jump", state["next"]), True


class FakeSpeech:
    """Scripted text for interface work and tests without a GPU."""
    TEXT = {"pt": "Bom dia a todos e bem-vindos a este encontro. Hoje vamos falar sobre o futuro do trabalho e sobre a forma "
                  "como a tecnologia está a mudar as nossas empresas. Agradeço ao Daniel Nunes, que preparou esta sessão. "
                  "Depois da pausa para o almoço, teremos uma conversa com os nossos convidados. ",
            "en": "Good morning everyone and welcome to this event. Today we are going to talk about the future of work "
                  "and how technology is changing our companies. After the lunch break we will have a conversation with our guests. "}
    SWAP = {"Bom dia": "Good morning everyone and welcome to this meeting.", "Hoje": "Today we are going to talk about the future of work and how technology is changing our companies.",
            "Agradeço": "I would like to thank Daniel Nunes, who prepared this session.", "Depois": "After the lunch break, we will have a conversation with our guests.",
            "Good": "Bom dia a todos e bem-vindos a este evento.", "Today": "Hoje vamos falar sobre o futuro do trabalho e sobre como a tecnologia está a mudar as nossas empresas.",
            "After": "Depois da pausa para o almoço, teremos uma conversa com os nossos convidados."}

    def session(self, feed, begin, lang, mode, seg, changed):
        for word in self.TEXT.get(lang, self.TEXT["en"]).split():
            if not feed.wait(begin + SR * 3 // 10, changed):
                return begin, True
            begin += SR * 3 // 10
            send(k="lag", s=0.8)
            seg.add(" " + word, begin / SR, 0.6)
        return begin, True

    @classmethod
    def load(cls, src, dst):
        return lambda text: (time.sleep(0.4), next((v for k, v in cls.SWAP.items() if text.startswith(k)), "[" + text + "]"))[1]


def main():
    fake = "--fake" in sys.argv
    feed, cfg = Feed(), {"lang": "pt", "target": "en", "mode": "rapido", "translate": True, "terms": []}
    ver, ready = [0], threading.Event()
    trans = Translator(FakeSpeech.load if fake else load_marian)

    def phrase(pid, text):
        if cfg["translate"]:
            trans.jobs.put((pid, text, cfg["lang"], cfg["target"]))
    seg = Segmenter(phrase)

    def reader():
        src = sys.stdin.buffer
        while True:
            head = src.read(5)
            if len(head) < 5:
                os._exit(0)
            body = src.read(struct.unpack("<I", head[1:])[0])
            if head[:1] == b"A":
                feed.push(np.frombuffer(body, np.float32))
                continue
            m = json.loads(body)
            if m["k"] == "config":
                if any(m[x] != cfg.get("next", cfg)[x] for x in ("lang", "mode")):
                    # The phrase being said ends in the old pair of languages.
                    cfg["next"] = {x: m[x] for x in ("lang", "mode", "target")}
                    ver[0] += 1
                else:
                    cfg.get("next", cfg)["target"] = m["target"]
                cfg["translate"] = m["translate"]
                trans.jobs.put((None, "", m["lang"], m["target"]))  # load it before the first phrase
                seg.set_terms(m["terms"])
            elif m["k"] == "start":
                seg.next_id = m["id"]
                feed.start()
            elif m["k"] == "stop":
                feed.stop()
    threading.Thread(target=reader, daemon=True).start()

    try:
        send(k="state", state="loading")
        gpu = "Simulação"
        if fake:
            speech = FakeSpeech()
        else:
            from device import pick

            def start():
                s = Speech()
                trans.models.clear()
                for pair in (("pt", "en"), ("en", "pt")):
                    trans.models[pair] = load_marian(*pair)
                # Warm-up on noise, with its output thrown away. It also proves the card can run it all.
                class Mute(Segmenter):
                    def add(self, *_): pass
                warm = Feed()
                warm.start()
                warm.push((np.random.default_rng(0).normal(0, 0.01, SR * 4)).astype(np.float32))
                warm.stop()
                s.session(warm, 0, "pt", "rapido", Mute(lambda *_: None), lambda: False)
                trans.models[("pt", "en")]("Bom dia.")
                return s
            dev, gpu = pick()
            try:
                speech = start()
            except Exception:
                if dev == "cpu":
                    raise
                import traceback
                traceback.print_exc()
                os.environ["CAPSHOW_DEVICE"] = "cpu"
                dev, gpu = pick()
                speech = start()
                send(k="warn", text="A placa gráfica não funcionou com o motor. O CAPSHOW está a usar o processador, com mais atraso.")
            if dev == "cpu":
                gpu = "Processador, com mais atraso"
    except Exception as e:
        import traceback
        traceback.print_exc()
        send(k="state", state="error", text=f"{type(e).__name__}: {str(e)[:300]}")
        os._exit(3)
    trans.start()
    send(k="state", state="ready", gpu=gpu, vram=vram())

    epoch = -1
    while True:
        with feed.cond:
            while feed.epoch == epoch or not (feed.live or feed.total):
                feed.cond.wait()
            epoch = feed.epoch
        pos = -SR // 2  # half a second of silence before the first word
        while True:
            if "next" in cfg:
                seg.close()
                cfg.update(cfg.pop("next"))
            seg.lang = cfg["lang"]
            v = ver[0]
            pos, _ = speech.session(feed, pos, cfg["lang"], cfg["mode"], seg,
                                       lambda: ver[0] != v or feed.epoch != epoch)
            if feed.epoch != epoch or (not feed.live and ver[0] == v):
                break
        seg.close()
        send(k="stopped", vram=vram())


def vram():
    if "--fake" in sys.argv:
        return None
    try:
        import torch
        from device import peak, pick
        return peak(pick()[0])
    except ImportError:
        return None


if __name__ == "__main__":
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    main()
