"""Settings and transcripts on disk."""
import csv
import io
import json
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from i18n import tr
from render import STYLE

DATA = Path(os.environ.get("CAPSHOW_DATA") or Path(__file__).resolve().parent.parent / "dados")
SESSIONS = DATA / "transcricoes"
MACHINE = dict(audio=dict(kind="device", device="", channels=[0], url="", gain=0), ui="",
               voice=dict(on=False, name="pt-homem"),
               listen=dict(device="", volume=70, src="input"),
               mix=dict(input=dict(db=0, mute=False), voice=dict(db=0, mute=False), master=dict(db=0, mute=False), duck=False, duckDb=-15,
                        card=dict(on=True, src="voice", db=0, device=""), ndi=dict(on=False, src="master", db=0),
                        hdmi=dict(on=False, src="master", db=0, device=""), deck=dict(on=False, src="master", db=0), web=dict(on=False, src="master", db=0), room=dict(on=True, src="both", db=0)),
               ndi=dict(on=False, name="CAPSHOW", content="original"),
               web=dict(on=False, ip="0.0.0.0", port=8711),
               hdmi=dict(monitor="", content="original", key="#00B140"),
               # way: "two" (fill and key on two outputs), "external" (the card splits them), "chroma" or "internal" (over its input)
               deck=dict(on=False, way="", fill="", key="", mode="Hp50", color="#00B140", content="original"),
               room=dict(on=False, url="", key="", split=True), event="")


def new_event(name):
    return dict(id=str(time.time_ns()), name=name, lang="pt", target="en", translate=True, mode="rapido", clearAfter=6,
                terms=[], style=dict(STYLE))


def merge(base, saved):
    """Saved values over the defaults, at any depth, so new versions can add settings."""
    return {k: merge(v, saved.get(k) if isinstance(saved.get(k), dict) else {}) if isinstance(v, dict) else saved.get(k, v) for k, v in base.items()}


class Settings:
    def __init__(self):
        SESSIONS.mkdir(parents=True, exist_ok=True)
        self.path = DATA / "definicoes.json"
        d = {}
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except ValueError:
            self.path.replace(self.path.with_suffix(".estragado.json"))
        saved = d.get("machine", {})
        self.machine = merge(MACHINE, saved)
        if "mix" not in saved and saved.get("voice", {}).get("device"):  # 0.3 kept the voice output here
            self.machine["mix"]["card"]["device"] = saved["voice"]["device"]
        if "split" not in saved.get("room", {}):  # 0.6.0 could only send one sound, mixed or not
            self.machine["mix"]["room"]["src"] = "both"
        self.events = d.get("events") or [new_event("Evento 1")]
        for e in self.events:
            for k, v in new_event("").items():
                e.setdefault(k, v)
            e["style"] = {**STYLE, **e["style"]}
            if e["target"] == e["lang"]:  # events from before 0.3 only had pt and en
                e["target"] = "pt" if e["lang"] == "en" else "en"
        if not any(e["id"] == self.machine["event"] for e in self.events):
            self.machine["event"] = self.events[0]["id"]

    @property
    def event(self):
        return next(e for e in self.events if e["id"] == self.machine["event"])

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(machine=self.machine, events=self.events), ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)


class Transcript:
    """One file per live session, one JSON line per phrase, on disk as soon as it exists."""

    def __init__(self, event, lang):
        self.start = datetime.now()
        safe = re.sub(r"[^\w -]", "", event).strip()[:50] or "Evento"
        self.id = f"{self.start:%Y-%m-%d_%H-%M-%S}_{safe}"
        self.file = open(SESSIONS / f"{self.id}.jsonl", "a", encoding="utf-8")
        self.write(dict(event=event, start=self.start.isoformat(timespec="milliseconds"), lang=lang))

    def write(self, row):
        self.file.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.file.flush()
        os.fsync(self.file.fileno())

    def clock(self, t):
        return (self.start + timedelta(seconds=t)).strftime("%H:%M:%S")

    def close(self):
        self.file.close()


def load(sid):
    if not re.fullmatch(r"[\w -]+", sid):
        raise KeyError(sid)
    path = SESSIONS / f"{sid}.jsonl"
    if not path.is_file():
        raise KeyError(sid)
    head, rows = {}, {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue  # last line cut by a power failure
        if "event" in r:
            head = r
        elif "text" in r:
            rows[r["id"]] = r
        elif r.get("id") in rows:
            rows[r["id"]].update(tr=r["tr"], to=r.get("to", ""))
    return head, list(rows.values())


def sessions():
    out = []
    for p in sorted(SESSIONS.glob("*.jsonl"), reverse=True):
        try:
            head, rows = load(p.stem)
            out.append(dict(id=p.stem, event=head.get("event", p.stem), start=head.get("start", ""),
                            phrases=len(rows), seconds=rows[-1]["t1"] if rows else 0))
        except (KeyError, OSError):
            pass
    return out


def _cues(rows, key):
    """Short cues (two lines of 42) with time shared out by length."""
    last = 0.0
    for r in rows:
        text = r.get(key, "")
        if not text:
            continue
        lines = [""]
        for w in text.split():
            if lines[-1] and len(lines[-1]) + 1 + len(w) > 42:
                lines.append("")
            lines[-1] = (lines[-1] + " " + w).strip()
        parts = ["\n".join(lines[i:i + 2]) for i in range(0, len(lines), 2)]
        a, total = max(last, r["t0"]), sum(map(len, parts))
        span = max(r["t1"] - a, 0.9 * len(parts))
        for p in parts:
            b = a + span * len(p) / total
            yield a, b, p
            a = b
        last = a


def export(sid, kind):
    head, rows = load(sid)
    if kind in ("srt-original", "srt-traducao"):
        def ts(t):
            ms = round(t * 1000)
            return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
        body = "\n".join(f"{i}\n{ts(a)} --> {ts(b)}\n{t}\n"
                         for i, (a, b, t) in enumerate(_cues(rows, "text" if kind == "srt-original" else "tr"), 1))
        return f"{sid}.{'original' if kind == 'srt-original' else 'traducao'}.srt", body.encode("utf-8")
    if kind == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow([tr(x) for x in ("Hora", "Início (s)", "Fim (s)", "Língua", "Original", "Traduzido para", "Tradução")])

        def cell(t):  # spoken text must never run as a formula in Excel
            return "'" + t if t[:1] in "=+-@" else t
        for r in rows:
            w.writerow([r["hora"], f"{r['t0']:.1f}".replace(".", ","), f"{r['t1']:.1f}".replace(".", ","),
                        r["lang"], cell(r["text"]), r.get("to", ""), cell(r.get("tr", ""))])
        return f"{sid}.csv", buf.getvalue().encode("utf-8-sig")
    if kind == "txt":
        out = [head.get("event", ""), head.get("start", "")[:19].replace("T", " "), ""]
        for r in rows:
            out.append(f"[{r['hora']}] {r['text']}")
            if r.get("tr"):
                out.append(f"           {r['tr']}")
        return f"{sid}.txt", "\r\n".join(out + [""]).encode("utf-8-sig")
    raise KeyError(kind)
