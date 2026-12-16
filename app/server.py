"""CAPSHOW server: state, audio, captions and outputs. The window is just a client."""
import asyncio
import json
import os
import re
import socket
import struct
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import numpy as np
from aiohttp import WSMsgType, web

import audio
import deck
import i18n
import langs
import mixer
import render
import store
import uplink
from i18n import tr

HERE = Path(__file__).resolve().parent
FAKE = bool(os.environ.get("CAPSHOW_FAKE"))
CONTENTS = ("original", "traducao", "ambos")
SAMPLE = dict(pt="É assim que as legendas vão aparecer no ecrã durante o evento.", en="This is how the captions will look on screen during the event.",
              es="Así se verán los subtítulos en la pantalla durante el evento.", fr="Voici comment les sous-titres apparaîtront à l'écran pendant l'événement.",
              de="So werden die Untertitel während der Veranstaltung auf dem Bildschirm aussehen.", it="Ecco come appariranno i sottotitoli sullo schermo durante l'evento.",
              nl="Zo zien de ondertitels eruit op het scherm tijdens het evenement.", pl="Tak będą wyglądać napisy na ekranie podczas wydarzenia.",
              ro="Așa vor arăta subtitrările pe ecran în timpul evenimentului.", sv="Så här kommer undertexterna att se ut på skärmen under evenemanget.",
              uk="Ось так виглядатимуть субтитри на екрані під час заходу.", ru="Так будут выглядеть субтитры на экране во время мероприятия.")
REPO = "NunesDanielPT/Capshow"
VERSION = os.environ.get("CAPSHOW_VERSION", "")


class Locked(Exception):
    pass


def addresses():
    """IPv4 of every network card: the user picks where the web page is served."""
    found = {"127.0.0.1"}
    try:
        found |= {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        pass
    return sorted(found)


class App:
    def __init__(self, port):
        self.port, self.set = port, store.Settings()
        self.state, self.engine = "parado", dict(state="off", text="", gpu="", vram=None)
        self.hidden, self.lag, self.warn = False, None, ""
        self.src, self.src_key, self.src_ok, self.src_msg = None, None, False, ""
        self.ndi, self.ndi_msg, self.web, self.web_msg = None, "", None, ""
        self.quiet_since = time.monotonic()
        self.orig, self.trans, self.changed = render.Track(), render.Track(), 0.0
        self.ui, self.outs = set(), {}
        self.drawn, self.sent = {}, {}
        self.dirty = asyncio.Event()
        self.script, self.rows, self.next_id, self.live_since = None, [], 1, None
        self.proc, self.test_stream, self.pending = None, False, []
        self.ear, self.ear_msg = None, ""
        self.desk = mixer.Mixer(self.set)
        self.desk.start()
        self.cards, self.card_msg = {}, {"card": "", "hdmi": ""}
        self.deck_closing = False
        self.deck, self.deck_opts, self.deck_msg, self.deck_up, self.deck_info = None, None, "", {}, dict(driver=True, cards=[])
        self.up, self.up_info = None, dict(state="", msg="", name="", sound="", why="", people=None)
        self.hearers = {}  # browser listeners: queue -> quality
        self.heard = []
        i18n.current[0] = self.set.machine["ui"] or "pt"
        self.pack = dict(id="", state="", log=[], pct=None)
        self.pack_proc = None
        self.mouth_proc, self.mouth_state, self.mouth_msg, self.speaking = None, "off", "", 0
        self.update = dict(state="", latest="", pct=0, path="", text="")

    # ---------- engine ----------
    async def engine_loop(self):
        args = [sys.executable, str(HERE / "worker.py")] + (["--fake"] if FAKE else [])
        fails = 0
        while True:
            began = time.monotonic()
            self.engine = dict(state="loading", text="", gpu="", vram=None)
            self.push_state()
            with open(store.DATA / "motor.log", "ab") as log:
                self.proc = await asyncio.create_subprocess_exec(
                    *args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, limit=1 << 20,
                    creationflags=audio.NO_WINDOW)
            self.config_engine()
            async for line in self.proc.stdout:
                try:
                    self.on_engine(json.loads(line))
                except Exception as e:
                    print("engine message:", repr(e), flush=True)
            self.proc, text = None, self.engine["text"]
            fails = fails + 1 if time.monotonic() - began < 60 else 1
            self.engine = dict(state="error" if fails >= 3 else "loading", gpu="", vram=None,
                               text=text or tr("O motor parou. A reiniciar."))
            if self.state == "a terminar":
                self.finish()
            self.push_state()
            await asyncio.sleep(2 if fails < 3 else 20)

    def to_engine(self, kind, body):
        if self.proc and self.proc.stdin and not self.proc.stdin.is_closing():
            # If the engine hangs, drop audio instead of filling memory.
            if kind == b"A" and self.proc.stdin.transport.get_write_buffer_size() > 16000 * 4 * 60:
                return
            self.proc.stdin.write(kind + struct.pack("<I", len(body)) + body)

    def control(self, **m):
        self.to_engine(b"C", json.dumps(m).encode())

    def config_engine(self):
        e = self.set.event
        self.control(k="config", lang=e["lang"], target=e["target"], mode=e["mode"], translate=e["translate"], terms=e["terms"])

    def on_engine(self, m):
        k = m["k"]
        if k == "state":
            self.engine = dict(state=m["state"], text=m.get("text", ""), gpu=m.get("gpu", ""), vram=m.get("vram"))
            if m["state"] == "ready" and self.state == "ao vivo":
                # Restarted in the middle of a show: carry on by itself.
                self.offset = time.monotonic() - self.live_t0
                self.control(k="start", id=self.next_id)
            self.push_state()
        elif k == "lag":
            self.lag = m["s"]
        elif k == "warn":
            self.warn = tr(m["text"])
            self.push_state()
        elif k == "live" and self.script:
            self.orig.set_tail(m["text"])
            self.touch()
            self.tell(dict(t="live", id=m["id"], hora=self.script.clock(m["t0"] + self.offset), text=m["text"]))
            if self.up:
                self.up.live(dict(t="live", session=self.script.id, id=m["id"], at=self.when(m["t0"] + self.offset), lang=m.get("lang", self.set.event["lang"]), text=m["text"]))
        elif k == "phrase" and self.script:
            row = dict(id=m["id"], t0=round(m["t0"] + self.offset, 2), t1=round(m["t1"] + self.offset, 2),
                       hora=self.script.clock(m["t0"] + self.offset), lang=m["lang"], text=m["text"])
            self.next_id = m["id"] + 1
            self.script.write(row)
            self.rows.append(row)
            self.orig.commit(m["text"])
            self.touch()
            self.tell(dict(t="phrase", row=row))
            if self.up:
                self.up.phrase(self.for_room(row))
        elif k == "translation" and self.script:
            row = next((r for r in reversed(self.rows) if r["id"] == m["id"]), None)
            if row:
                row["tr"], row["to"] = m["text"], m["lang"]
                self.script.write(dict(id=m["id"], tr=m["text"], to=m["lang"]))
                self.speak(m["id"], m["text"], m["lang"])
                self.pending += m["text"].split()
                self.tell(dict(t="phrase", row=row))
                if self.up:
                    self.up.phrase(self.for_room(row))
        elif k == "stopped" and self.state == "a terminar":
            asyncio.get_running_loop().call_later(4 if self.set.event["translate"] else 0.2, self.finish)

    # ---------- live ----------
    def go_live(self):
        if self.state != "parado":
            return
        if self.engine["state"] != "ready":
            raise ValueError(tr("O motor ainda não está pronto."))
        a = self.set.machine["audio"]
        if not (a["url"] if a["kind"] == "stream" else a["device"]):
            raise ValueError(tr("Escolhe primeiro a entrada de áudio nas Definições."))
        self.script = store.Transcript(self.set.event["name"], self.set.event["lang"])
        self.rows, self.next_id, self.offset, self.warn = [], 1, 0.0, ""
        self.live_t0, self.live_since, self.state = time.monotonic(), time.time(), "ao vivo"
        self.quiet_since = time.monotonic()
        self.clear()
        self.source()
        self.config_engine()
        self.control(k="start", id=1)
        self.tell(dict(t="rows", rows=[]))
        self.room_session()
        self.push_state()

    def end_live(self):
        if self.state != "ao vivo":
            return
        self.state = "a terminar"
        self.control(k="stop")
        self.push_state()
        asyncio.get_running_loop().call_later(20, self.finish)

    def finish(self):
        if self.state != "a terminar":
            return
        self.script.close()
        if self.up:
            self.up.end()
        self.script, self.state, self.live_since, self.lag = None, "parado", None, None
        self.clear()
        self.source()
        self.push_state()

    def clear(self):
        self.pending = []
        self.orig.clear()
        self.trans.clear()
        self.dirty.set()
        if self.up:
            self.up.clear()

    def touch(self):
        self.changed = time.monotonic()
        self.dirty.set()

    # ---------- audio ----------
    def source(self):
        a = self.set.machine["audio"]
        key = None
        if a["kind"] == "stream":
            if a["url"] and (self.test_stream or self.state != "parado"):
                key = ("stream", a["url"])
        elif a["device"]:
            key = ("device", a["device"], tuple(a["channels"]))
        if key == self.src_key:
            return
        if self.src:
            self.src.close()
        self.src, self.src_key, self.src_ok, self.src_msg = None, key, False, ""
        self.desk.input.clear()
        if key:
            loop, token = asyncio.get_running_loop(), object()
            self.token = token

            down = audio.Resample(48000, audio.SR, 2, 1)

            def sink(x):
                # The input volume acts before everything: meters, desk and engine.
                g = 10 ** (self.set.machine["audio"]["gain"] / 20)
                x = np.clip(x * g, -1, 1) if g != 1 else x
                if self.token is token:
                    self.desk.input.push(x)
                    y = down(x)
                    loop.call_soon_threadsafe(lambda: self.on_audio(y) if self.token is token else None)

            def status(ok, msg):
                loop.call_soon_threadsafe(lambda: self.on_source(ok, msg) if self.token is token else None)
            self.src = (audio.Stream(key[1], sink, status) if key[0] == "stream"
                        else audio.Device(key[1], list(key[2]), sink, status))

    def on_source(self, ok, msg):
        self.src_ok, self.src_msg = ok, msg
        self.push_state()

    def speaker(self, device, done):
        """A card for the desk. done(ok, message) arrives on the event loop."""
        loop = asyncio.get_running_loop()
        return audio.Speaker(device, lambda ok, msg: loop.call_soon_threadsafe(done, ok, msg))

    def listen(self, on):
        if self.ear:
            self.ear.close()
        self.ear, self.ear_msg = None, ""
        if on:
            def done(ok, msg):
                if self.ear is ear:
                    self.ear_msg = msg
                    if not ok:
                        self.ear = self.desk.ear = None
                    self.push_state()
            ear = self.ear = self.speaker(self.set.machine["listen"]["device"], done)
        self.desk.ear = self.ear

    def apply_mix(self):
        """Open what the desk needs and close what it does not."""
        m = self.set.machine["mix"]
        for name in ("card", "hdmi"):
            o = m[name]
            # Nothing to play yet: do not hold a card open for a voice that is off.
            want = o["on"] and (o["src"] != "voice" or self.set.machine["voice"]["on"]) and (name == "card" or o["device"])
            have = self.cards.get(name)
            if have and (not want or have.name != o["device"]):
                self.desk.route(name, None)
                have.close()
                self.cards.pop(name)
                have = None
            if not want:
                self.card_msg[name] = ""
            elif not have:
                self.card_msg[name] = ""

                def done(ok, msg, name=name):
                    if self.cards.get(name) is sp[0]:
                        self.card_msg[name] = "" if ok else msg
                        if not ok:
                            self.desk.route(name, None)
                            self.cards.pop(name)
                        self.push_state()
                sp = [self.speaker(o["device"], done)]
                self.cards[name] = sp[0]
                self.desk.route(name, sp[0].push)
        self.apply_deck()
        self.desk.route("ndi", self.ndi.sound if self.ndi and m["ndi"]["on"] else None)
        loop = asyncio.get_running_loop()
        self.desk.route("web", (lambda b: loop.call_soon_threadsafe(self.on_web_sound, b)) if m["web"]["on"] and self.web else None)

        self.desk.route("room", self.up.sound if self.up and m["room"]["on"] else None)
        if self.up:
            self.up.set_sound(m["room"]["on"] and ("both" if m["room"]["src"] == "both" else "one"), self.set.machine["voice"]["on"])

    # ---------- event platform ----------
    def when(self, t):
        """Time of day of a moment in the session, with the computer's time zone."""
        return (self.script.start + timedelta(seconds=t)).astimezone().isoformat(timespec="milliseconds")

    def for_room(self, row):
        d = dict(t="phrase", session=self.script.id, id=row["id"], at=self.when(row["t0"]), end=self.when(row["t1"]), lang=row["lang"], text=row["text"])
        return {**d, "tr": row["tr"], "to": row["to"]} if row.get("tr") else d

    def session(self):
        e = self.set.event
        return dict(id=self.script.id, event=e["name"], lang=e["lang"], target=e["target"] if e["translate"] else "", start=self.when(0))

    def room_session(self):
        if self.up and self.script:
            self.up.begin(self.session(), [self.for_room(r) for r in self.rows[-uplink.KEEP:]])

    def apply_room(self):
        r = self.set.machine["room"]
        if self.up:
            self.desk.route("room", None)
            self.up.close()
            self.up = None
        self.up_info = dict(state="", msg="", name="", sound="", why="", people=None)
        if r["on"] and r["url"]:
            loop = asyncio.get_running_loop()
            self.up_info["state"] = "a ligar"
            self.up = uplink.Uplink(r["url"], r["key"], VERSION, lambda who, i: loop.call_soon_threadsafe(self.on_room, who, i))
            self.up.start()
            self.up.show(not self.hidden)
            self.room_session()

    def on_room(self, who, info):
        if who is self.up:
            if info["msg"] != self.up_info["msg"] or info["state"] != self.up_info["state"]:
                print("platform:", info["state"], info["msg"], flush=True)
            self.up_info = info
            self.push_state()

    def on_web_sound(self, block):
        if not self.hearers:
            return
        self.heard.append(block)
        if len(self.heard) < 3:  # 60 ms packets
            return
        a, self.heard = np.concatenate(self.heard), []
        full = (a * 32767).astype("<i2").tobytes()
        light = (a.reshape(-1, 2, 2).mean(axis=(1, 2)) * 32767).astype("<i2").tobytes()  # 24 kHz mono, for phones
        for q, light_one in list(self.hearers.items()):
            if q.qsize() < 25:  # a bad connection loses sound instead of filling memory
                q.put_nowait(light if light_one else full)

    async def h_sound_ws(self, r):
        ws = web.WebSocketResponse(heartbeat=5)
        await ws.prepare(r)
        q = asyncio.Queue()
        self.hearers[q] = "leve" in r.query

        async def pump():
            while True:
                await ws.send_bytes(await q.get())
        task = asyncio.create_task(pump())
        self.push_state()
        try:
            async for _ in ws:
                pass
        finally:
            task.cancel()
            self.hearers.pop(q, None)
            self.push_state()
        return ws

    async def h_sound_js(self, r):
        return web.FileResponse(HERE / "ui/som.js", headers={"Cache-Control": "no-store"})

    async def h_sound(self, r):
        return web.FileResponse(HERE / "ui/som.html", headers={"Cache-Control": "no-store"})

    def on_audio(self, x):
        if len(x) and float(np.abs(x).max()) > 0.003:
            self.quiet_since = time.monotonic()
        if self.state == "ao vivo":
            self.to_engine(b"A", x.astype(np.float32).tobytes())

    # ---------- spoken translation ----------
    def apply_voice(self, restart=False):
        v = self.set.machine["voice"]
        if self.mouth_proc and (restart or not v["on"]):
            self.mouth_proc.kill()
            self.mouth_proc = None
        if restart or not v["on"]:
            self.desk.voice.clear()
        self.speaking = 0
        if not v["on"]:
            self.mouth_state, self.mouth_msg = "off", ""
            return
        if not langs.voice_ready() and not FAKE:
            v["on"] = False
            self.mouth_state, self.mouth_msg = "off", ""
            raise ValueError(tr("Descarrega primeiro a voz em Definições, Voz."))
        if not self.mouth_proc:
            self.mouth_state = "loading"
            asyncio.create_task(self.voice_loop(v["name"]))

    async def voice_loop(self, name):
        with open(store.DATA / "voz.log", "ab") as log:
            p = self.mouth_proc = await asyncio.create_subprocess_exec(
                sys.executable, str(HERE / "voice.py"), name, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, creationflags=audio.NO_WINDOW)
        up = audio.Resample(24000, 48000, 1, 2)
        try:
            while True:
                kind, n = struct.unpack("<cI", await p.stdout.readexactly(5))
                body = await p.stdout.readexactly(n)
                if self.mouth_proc is not p:
                    return
                if kind == b"A":
                    self.desk.voice_done = False
                    self.desk.voice.push(up(np.frombuffer(body, np.float32)))
                    continue
                m = json.loads(body)
                if m["k"] == "ready":
                    self.mouth_state = "ready"
                elif m["k"] == "done":
                    self.speaking = max(0, self.speaking - 1)
                    self.desk.voice_done = not self.speaking
                self.push_state()
        except asyncio.IncompleteReadError:
            if self.mouth_proc is p:
                self.mouth_proc, self.mouth_state, self.mouth_msg = None, "error", tr("A voz parou. Desliga e volta a ligar.")
                self.push_state()

    def speak(self, pid, text, lang):
        if self.mouth_state != "ready" or not text:
            return
        if lang not in langs.SPOKEN:
            self.mouth_msg = tr("Ainda não há voz para esta língua.")
            return self.push_state()
        # Speech takes longer than captions. Hurry a little when behind, and skip rather than drift away.
        behind = self.desk.voice.size / mixer.RATE + 4 * self.speaking
        if behind > 25:
            self.mouth_msg = tr("A voz ficou para trás e saltou uma frase.")
            return self.push_state()
        self.mouth_msg = ""
        self.speaking += 1
        self.mouth_proc.stdin.write(json.dumps(dict(id=pid, text=text, lang=lang, speed=1.3 if behind > 12 else 1.15 if behind > 6 else 1)).encode() + b"\n")

    # ---------- extra languages and voice: downloads ----------
    async def run_pack(self, action, pack):
        if self.pack_proc:
            raise ValueError(tr("Já há uma transferência a decorrer."))
        self.pack = dict(id=pack, state="a descarregar" if action == "install" else "a apagar", log=[], pct=None)
        env = {k: v for k, v in os.environ.items() if k != "HF_HUB_OFFLINE"}
        env.update(HF_HUB_DISABLE_PROGRESS_BARS="1", PYTHONIOENCODING="utf-8")
        python = re.sub(r"pythonw(\.exe)$", r"python\1", sys.executable, flags=re.I)
        p = self.pack_proc = await asyncio.create_subprocess_exec(
            python, "-u", str(HERE / "models.py"), action, pack, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env=env, creationflags=audio.NO_WINDOW, limit=1 << 20)
        self.push_state()

        async def follow():
            good = False
            async for raw in p.stdout:
                line = raw.decode("utf-8", "replace").rstrip()[:300]
                if line == "@@ok":
                    good = True
                    continue
                if not line or line.startswith("@@") or "HF_TOKEN" in line:
                    continue
                pct = re.search(r"\((\d+)%\)$", line)
                log = self.pack["log"]
                if pct:
                    self.pack["pct"] = int(pct[1])
                # A progress line replaces the previous one of the same file.
                if pct and log and log[-1].split(":")[0] == line.split(":")[0] and log[-1].endswith("%)"):
                    log[-1] = line
                else:
                    log.append(line)
                    del log[:-200]
                self.tell(dict(t="pack", pack=self.pack))
            await p.wait()
            stopped = self.pack["state"] == "cancelada"
            self.pack.update(state="pronta" if good and action == "install" else "apagada" if good else "cancelada" if stopped else "falhou", pct=None)
            self.pack_proc = None
            e = self.set.event
            for k, d in (("lang", "pt"), ("target", "en")):
                if e[k] not in langs.installed():
                    e[k] = d
            if e["lang"] == e["target"]:
                e["lang"], e["target"] = "pt", "en"
            self.config_engine()
            self.push_state()
        asyncio.create_task(follow())

    # ---------- updates from GitHub ----------
    async def update_loop(self):
        while True:
            await self.check_update()
            await asyncio.sleep(6 * 3600)

    async def check_update(self):
        if self.update["state"] in ("a descarregar", "pronta"):
            return
        import aiohttp
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
                # GitHub's own test machines share addresses that run out of anonymous requests.
                key = os.environ.get("CAPSHOW_TOKEN")
                async with s.get(f"https://api.github.com/repos/{REPO}/releases/latest", headers={"User-Agent": "CAPSHOW", **({"Authorization": "Bearer " + key} if key else {})}) as r:
                    r.raise_for_status()
                    d = await r.json()
            latest = d["tag_name"].lstrip("v")
            number = lambda v: [int(x) for x in re.findall(r"\d+", v)]
            asset = next((x for x in d["assets"] if re.fullmatch(r"CAPSHOW-Setup-[\d.]+\.exe", x["name"])), None)
            newer = bool(VERSION and asset and number(latest) > number(VERSION))
            self.asset = asset
            self.update.update(state="nova" if newer else "atual", latest=latest, text="")
        except Exception as e:
            print("update check:", repr(e), flush=True)
            self.update.update(state="sem ligação", text="")
        self.push_state()

    async def get_update(self):
        import aiohttp
        import hashlib
        a, folder = self.asset, HERE.parent / "ferramentas" / "atualizacao"
        if not a["browser_download_url"].startswith(f"https://github.com/{REPO}/releases/download/"):
            raise ValueError(tr("A atualização falhou. Tenta de novo mais tarde."))
        self.update.update(state="a descarregar", pct=0, text="")
        self.push_state()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            target, digest, have = folder / a["name"], hashlib.sha256(), 0
            async with aiohttp.ClientSession() as s:
                async with s.get(a["browser_download_url"], headers={"User-Agent": "CAPSHOW"}) as r:
                    r.raise_for_status()
                    with open(target, "wb") as f:
                        async for chunk in r.content.iter_chunked(1 << 18):
                            f.write(chunk)
                            digest.update(chunk)
                            have += len(chunk)
                            self.update["pct"] = int(100 * have / a["size"])
                            self.tell(dict(t="update", update=self.update))
            want = a.get("digest") or ""
            if have != a["size"] or (want.startswith("sha256:") and want[7:] != digest.hexdigest()):
                target.unlink()
                raise RuntimeError("wrong file")
            self.update.update(state="pronta", path=a["name"])
        except Exception as e:
            print("update:", repr(e), flush=True)
            self.update.update(state="nova", text=tr("A atualização falhou. Tenta de novo mais tarde."))
        self.push_state()

    async def translation_loop(self):
        """A translation arrives whole. Roll it in at reading pace, or its first lines would be lost."""
        while True:
            await asyncio.sleep(0.15)
            if self.pending:
                n = 1 + len(self.pending) // 15
                self.trans.commit(" ".join(self.pending[:n]))
                del self.pending[:n]
                self.touch()

    async def meter_loop(self):
        was = None
        while True:
            await asyncio.sleep(0.08)
            if self.ui:
                self.tell(dict(t="meter", lv={k: [round(float(x), 4) for x in v] for k, v in self.desk.levels().items()}, lag=self.lag))
            silent = bool(self.src_ok and time.monotonic() - self.quiet_since > 8)
            if silent != was:
                was = self.silent = silent
                self.push_state()
            limit = self.set.event["clearAfter"]
            if limit and (self.orig.done or self.orig.tail or self.trans.done) and time.monotonic() - self.changed > limit:
                self.clear()

    silent = False

    # ---------- captions ----------
    def blocks(self, content, orig, trans, style):
        out = []
        if content in ("original", "ambos"):
            out.append((orig.lines(style), style["color"]))
        if content in ("traducao", "ambos"):
            out.append((trans.lines(style), style["color2"]))
        return out

    def sample(self, content):
        e = self.set.event
        style, pair = e["style"], (SAMPLE[e["lang"]], SAMPLE[e["target"]])
        tracks = (render.Track(), render.Track())
        for t, text in zip(tracks, pair):
            t.commit(text)
        return render.draw(self.blocks(content, *tracks, style), style)

    async def draw_loop(self):
        last = {}
        while True:
            await self.dirty.wait()
            self.dirty.clear()
            style = self.set.event["style"]
            for c in CONTENTS:
                blocks = [] if self.hidden else self.blocks(c, self.orig, self.trans, style)
                key = json.dumps([blocks, style])
                if last.get(c) == key:
                    continue
                last[c] = key
                try:
                    d = self.drawn[c] = await asyncio.to_thread(render.draw, blocks, dict(style))
                    self.sent[c] = await asyncio.to_thread(self.packet, d)
                except Exception as e:
                    print("draw:", repr(e), flush=True)
                    continue
                self.to_outs(c, self.sent[c])
                if self.ndi and self.set.machine["ndi"]["content"] == c:
                    await asyncio.to_thread(self.ndi.show, await asyncio.to_thread(render.frame, d))
                if self.deck and self.set.machine["deck"]["content"] == c:
                    self.deck.show(d)
            if any(k.startswith("amostra-") and v for k, v in self.outs.items()):
                for c in CONTENTS:
                    if self.outs.get("amostra-" + c):
                        self.to_outs("amostra-" + c, self.packet(await asyncio.to_thread(self.sample, c)))
            await asyncio.sleep(0.03)

    @staticmethod
    def packet(drawn):
        """4 bytes with the top position, then the PNG. Empty = nothing on screen."""
        return struct.pack("<i", drawn[1]) + render.png(drawn[0]) if drawn else b""

    def to_outs(self, channel, data):
        for q in list(self.outs.get(channel, ())):
            # A slow viewer only needs the newest picture.
            while not q.empty():
                q.get_nowait()
            q.put_nowait(data)

    # ---------- outputs ----------
    def apply_ndi(self):
        n = self.set.machine["ndi"]
        if self.ndi and (not n["on"] or self.ndi.source != n["name"]):
            self.ndi.stop.set()
            self.ndi = None
        if n["on"] and not self.ndi:
            loop = asyncio.get_running_loop()

            def status(ok, msg):
                def do():
                    self.ndi_msg = msg
                    self.push_state()
                loop.call_soon_threadsafe(do)
            from ndi import Ndi
            self.ndi, self.ndi_msg = Ndi(n["name"], status), ""
            self.ndi.start()
        if self.ndi:
            self.ndi.show(render.frame(self.drawn.get(n["content"])))

    async def find_decks(self):
        """Which Blackmagic cards are there, and a sensible first choice for whoever never chose."""
        self.deck_info = await asyncio.to_thread(deck.cards)
        d, outs = self.set.machine["deck"], [c for c in self.deck_info["cards"] if c["out"] and c["active"]]
        if outs and not d["fill"]:
            best = next((c for c in outs if c["external"]), outs[0])
            d.update(fill=best["id"], way="external" if best["external"] else "two" if len(outs) > 1 else "chroma")
        ids = [c["id"] for c in outs if c["id"] != d["fill"]]
        if d["way"] == "two" and ids and d["key"] in ("", d["fill"]):
            d["key"] = ids[0]

    def apply_deck(self):
        d, sound = self.set.machine["deck"], self.set.machine["mix"]["deck"]["on"]
        opts = None
        if d["on"] and d["fill"]:
            opts = dict(fill=d["fill"], mode=d["mode"])
            opts.update(dict(key=d["key"]) if d["way"] == "two" else dict(way=d["way"]))
            if d["way"] == "chroma":
                opts["color"] = d["color"][1:]
            # Sound stays open, silent or not, so the desk can change it without a black frame.
            # Over incoming video it would replace the programme's own sound: only when asked.
            if d["way"] != "internal" or sound:
                opts["audio"] = 1
        if self.deck and (opts != self.deck_opts):
            old, self.deck, self.deck_closing = self.deck, None, True

            async def change():  # captions go on while the card lets go
                await asyncio.to_thread(old.close)
                self.deck_closing = False
                self.apply_deck()
                self.push_state()
            asyncio.create_task(change())
        if not d["on"]:
            self.deck_msg, self.deck_up = "", {}
        elif not opts:
            self.deck_msg = tr("Nenhuma placa Blackmagic encontrada.") if self.deck_info["driver"] else tr("Falta o Desktop Video da Blackmagic neste computador.")
        elif not self.deck and not self.deck_closing:
            loop = asyncio.get_running_loop()
            try:
                self.deck = deck.Deck(opts, lambda who, m: loop.call_soon_threadsafe(self.on_deck, who, m))
                self.deck.show(self.drawn.get(d["content"]))
            except OSError as e:
                print("deck:", repr(e), flush=True)
                self.deck_msg = tr("A saída Blackmagic não arrancou.")
        self.deck_opts = opts
        self.desk.route("deck", self.deck.sound if self.deck and sound else None)

    DECK_WHY = {"driver": "Falta o Desktop Video da Blackmagic neste computador.", "gone": "A placa escolhida não está ligada.", "output": "{x} não tem saída de vídeo disponível.",
                "mode": "{x} não aceita este formato.", "keymode": "{x} não faz key neste formato.", "keyer": "{x} não faz key sozinha.", "busy": "{x} está a ser usada por outro programa.",
                "stopped": "{x} parou de responder. A tentar de novo."}

    def on_deck(self, who, m):
        if who is not self.deck:
            return
        was = (self.deck_msg, dict(self.deck_up))
        if m["event"] in ("ready", "going"):
            self.deck_msg = ""
            self.deck_up = dict(together=m["together"], reference=m["reference"], late=m["late"])
        elif m["event"] == "error":
            self.deck_msg = tr(self.DECK_WHY.get(m["why"], "A saída Blackmagic fechou. A tentar de novo."), x=m.get("what", ""))
        elif m["event"] == "end":
            self.desk.route("deck", None)
            self.deck, self.deck_up = None, {}
            self.deck_msg = self.deck_msg or tr("A saída Blackmagic fechou. A tentar de novo.")
            # Someone may plug the card back in, or close the program that holds it.
            asyncio.get_running_loop().call_later(4, self.apply_deck)
        if was != (self.deck_msg, self.deck_up):
            if self.deck_msg != was[0]:
                print("deck:", self.deck_msg or "on air", flush=True)
            self.push_state()

    async def apply_web(self):
        w = self.set.machine["web"]
        if self.web:
            await self.web.cleanup()
            self.web = None
        self.web_msg = ""
        if w["on"]:
            a = web.Application()
            a.add_routes([web.get("/", lambda r: web.HTTPFound("/legendas/original")),
                          web.get("/legendas/{content}", self.h_out), web.get("/ws/out/{channel}", self.h_out_ws),
                          web.get("/som", self.h_sound), web.get("/som.js", self.h_sound_js), web.get("/ws/som", self.h_sound_ws)])
            runner = web.AppRunner(a, access_log=None, shutdown_timeout=1)
            await runner.setup()
            try:
                await web.TCPSite(runner, w["ip"], w["port"]).start()
                self.web = runner
            except OSError:
                await runner.cleanup()
                self.web_msg = tr("O endereço {address} não está disponível.", address=f"{w['ip']}:{w['port']}")

    async def h_out(self, r):
        if r.match_info.get("content", "original") not in CONTENTS:
            raise web.HTTPNotFound()
        return web.FileResponse(HERE / "ui/out.html", headers={"Cache-Control": "no-store"})

    async def h_out_ws(self, r):
        ch = r.match_info["channel"]
        public = r.app is not self.main
        if ch not in CONTENTS and (public or ch.removeprefix("amostra-") not in CONTENTS):
            raise web.HTTPNotFound()
        ws = web.WebSocketResponse(heartbeat=5)
        await ws.prepare(r)
        q = asyncio.Queue()
        self.outs.setdefault(ch, set()).add(q)
        q.put_nowait(self.packet(await asyncio.to_thread(self.sample, ch[8:])) if ch.startswith("amostra-") else self.sent.get(ch, b""))
        if public:
            self.push_state()

        async def pump():
            while True:
                await ws.send_bytes(await q.get())
        task = asyncio.create_task(pump())
        ws.public = public
        self.viewers += public
        try:
            async for _ in ws:
                pass
        finally:
            task.cancel()
            self.outs[ch].discard(q)
            self.viewers -= public
            if public:
                self.push_state()
        return ws

    viewers = 0

    # ---------- control ----------
    def snapshot(self):
        return dict(t="state", state=self.state, since=self.live_since, hidden=self.hidden, engine=self.engine, warn=self.warn,
                    machine={**self.set.machine, "room": {**self.set.machine["room"], "key": ""}}, room=dict(self.up_info, key=bool(self.set.machine["room"]["key"])), event=self.set.event, events=[dict(id=e["id"], name=e["name"]) for e in self.set.events],
                    source=dict(ok=self.src_ok, msg=self.src_msg, silent=self.silent, testing=self.test_stream),
                    listen=dict(on=bool(self.ear), msg=self.ear_msg), version=VERSION, update=self.update, pack=self.pack,
                    voice=dict(state=self.mouth_state, msg=self.mouth_msg, ready=langs.voice_ready() or FAKE, speaks=list(langs.SPOKEN)),
                    langs=dict(installed=langs.installed() if not FAKE else list(langs.TAG), all=list(langs.TAG)), ndi=dict(msg=self.ndi_msg), web=dict(msg=self.web_msg, viewers=self.viewers, hearers=len(self.hearers), ok=bool(self.web)), cards=self.card_msg,
                    deck=dict(msg=self.deck_msg, up=self.deck_up, modes={k: v[0] for k, v in deck.MODES.items()}, **self.deck_info))

    def tell(self, msg):
        data = json.dumps(msg, ensure_ascii=False)
        for q in list(self.ui):
            if q.qsize() < 500:
                q.put_nowait(data)

    def push_state(self):
        self.tell(self.snapshot())

    async def command(self, m):
        c, live, M = m["c"], self.state != "parado", self.set.machine
        if c == "live":
            self.go_live()
        elif c == "stop":
            self.end_live()
        elif c == "hide":
            self.hidden = bool(m["on"])
            self.dirty.set()
            if self.up:
                self.up.show(not self.hidden)
        elif c == "clear":
            self.clear()
        elif c == "dismiss":
            self.warn = ""
        elif c == "audio":
            if live:
                raise Locked(tr("O áudio está bloqueado enquanto estás ao vivo."))
            a = dict(M["audio"])
            if m.get("kind") in ("device", "stream"):
                a["kind"] = m["kind"]
            if "device" in m:
                a.update(device=str(m["device"]), channels=[0])
            if "channels" in m:
                a["channels"] = sorted({int(x) for x in m["channels"]}) or [0]
            if "url" in m:
                a["url"] = str(m["url"]).strip()
            M["audio"] = a
            self.test_stream = bool(m.get("test", False)) if a["kind"] == "stream" else False
            self.source()
        elif c == "gain":
            M["audio"]["gain"] = max(-30, min(30, round(float(m["db"]), 1)))
        elif c == "mix":
            x = M["mix"]
            if "duck" in m:
                x["duck"] = bool(m["duck"])
            if "duckDb" in m:
                x["duckDb"] = max(-40, min(-3, float(m["duckDb"])))
            if m.get("ch") in x and isinstance(x[m["ch"]], dict):
                o = x[m["ch"]]
                if "db" in m:
                    o["db"] = max(mixer.OFF, min(10, round(float(m["db"]), 1)))
                for k in ("mute", "on"):
                    if k in m and k in o:
                        o[k] = bool(m[k])
                if "src" in o and (m.get("src") in mixer.SOURCES or (m.get("src") == "both" and ch == "room")):
                    o["src"] = m["src"]
                if "device" in m and "device" in o:
                    o["device"] = str(m["device"])
            self.apply_mix()
        elif c == "ui":
            M["ui"] = i18n.current[0] = "en" if m["lang"] == "en" else "pt"
        elif c == "voice":
            v = M["voice"]
            again = "name" in m
            if m.get("name") in ("pt-homem", "en-mulher"):
                v["name"] = m["name"]
            if "on" in m or again:
                v["on"] = bool(m.get("on", v["on"]))
                self.apply_voice(again)
                self.apply_mix()
        elif c == "pack":
            if live:
                raise Locked(tr("As transferências só se fazem fora do direto."))
            if m["id"] not in langs.EXTRA + ["voz"]:
                raise ValueError(tr("Comando desconhecido"))
            if m["do"] == "cancel":
                if self.pack_proc:
                    self.pack["state"] = "cancelada"
                    self.pack_proc.kill()
            elif m["do"] in ("install", "remove"):
                if m["id"] == "voz" and M["voice"]["on"]:
                    M["voice"]["on"] = False
                    self.apply_voice()
                await self.run_pack(m["do"], m["id"])
        elif c == "update":
            if live:
                raise Locked(tr("As transferências só se fazem fora do direto."))
            if m.get("check"):
                asyncio.create_task(self.check_update())
            elif self.update["state"] == "nova":
                asyncio.create_task(self.get_update())
        elif c == "listen":
            s, on = M["listen"], bool(m.get("on", self.ear))
            if "volume" in m:
                s["volume"] = max(0, min(100, int(m["volume"])))
            if m.get("src") in mixer.SOURCES:
                s["src"] = m["src"]
            if "device" in m:
                s["device"] = str(m["device"])
            if "device" in m and on or on != bool(self.ear):
                self.listen(on)
            # A stream is only connected during a show: to hear it before, connect it now.
            if on and M["audio"]["kind"] == "stream" and not live:
                self.test_stream = True
                self.source()
        elif c == "ndi":
            n = M["ndi"]
            n["on"] = bool(m.get("on", n["on"]))
            n["name"] = str(m.get("name", n["name"])).strip()[:60] or "CAPSHOW"
            if m.get("content") in CONTENTS:
                n["content"] = m["content"]
            self.apply_ndi()
            self.apply_mix()
        elif c == "room":
            r, was = M["room"], dict(M["room"])
            if "url" in m:
                r["url"] = uplink.check(uplink.room(str(m["url"]))) if str(m["url"]).strip() else ""
            if "key" in m:
                r["key"] = str(m["key"]).strip()[:500]
            r["on"] = bool(m.get("on", r["on"])) and bool(r["url"])
            if m.get("on") and not r["url"]:
                raise ValueError(tr("Escreve primeiro o endereço da sala em Definições, Saídas."))
            if r != was:
                self.apply_room()
                self.apply_mix()
        elif c == "deck":
            d = M["deck"]
            for k, allowed in (("content", CONTENTS), ("mode", deck.MODES), ("way", ("two", "external", "internal", "chroma"))):
                if m.get(k) in allowed:
                    d[k] = m[k]
            if re.fullmatch(r"#[0-9a-fA-F]{6}", m.get("color", "")):
                d["color"] = m["color"]
            for k, other in (("fill", "key"), ("key", "fill")):
                if k in m:
                    if str(m[k]) == d[other]:  # the same connector cannot be both: swap them
                        d[other] = d[k]
                    d[k] = str(m[k])
            d["on"] = bool(m.get("on", d["on"]))
            if m.get("refresh") or m.get("on") or "way" in m:
                await self.find_decks()
            self.apply_deck()
            if self.deck and "content" in m:
                self.deck.show(self.drawn.get(d["content"]))
        elif c == "web":
            w = M["web"]
            port = int(m.get("port", w["port"]))
            if not 1024 <= port <= 65535 or port == self.port:
                raise ValueError(tr("Escolhe uma porta entre 1024 e 65535, diferente da porta da app."))
            w.update(on=bool(m.get("on", w["on"])), port=port)
            if m.get("ip") in ["0.0.0.0"] + addresses():
                w["ip"] = m["ip"]
            await self.apply_web()
            self.apply_mix()
        elif c == "hdmi":
            h = M["hdmi"]
            if m.get("content") in CONTENTS:
                h["content"] = m["content"]
            if re.fullmatch(r"#[0-9a-fA-F]{6}", m.get("key", "")):
                h["key"] = m["key"]
            h["monitor"] = str(m.get("monitor", h["monitor"]))
        elif c == "event":
            e = self.set.event
            if "mode" in m and m["mode"] != e["mode"]:
                if live:
                    raise Locked(tr("O atraso só se muda fora do direto."))
                if m["mode"] in ("rapido", "fiavel"):
                    e["mode"] = m["mode"]
            have, was = langs.installed() if not FAKE else list(langs.TAG), (e["lang"], e["target"])
            if m.get("lang") in have:
                if m["lang"] == e["target"]:
                    e["target"] = e["lang"]
                e["lang"] = m["lang"]
            if m.get("target") in have:
                if m["target"] == e["lang"]:
                    e["lang"] = e["target"]
                e["target"] = m["target"]
            if (e["lang"], e["target"]) != was:
                self.clear()
            if "translate" in m:
                e["translate"] = bool(m["translate"])
            if "name" in m:
                e["name"] = str(m["name"]).strip()[:80] or e["name"]
            if "clearAfter" in m:
                e["clearAfter"] = max(0, min(60, int(m["clearAfter"])))
            if "terms" in m:
                e["terms"] = [[str(a).strip()[:100], str(b).strip()[:100]] for a, b in m["terms"] if str(a).strip() and str(b).strip()][:500]
            self.config_engine()
            if live and self.up and self.script and {"lang", "target", "translate"} & set(m):
                self.up.change(self.session())
        elif c == "style":
            self.style(m["style"])
        elif c in ("new", "open", "delete"):
            if live:
                raise Locked(tr("Não podes mudar de evento enquanto estás ao vivo."))
            if c == "new":
                e = store.new_event(str(m["name"]).strip()[:80] or "Evento")
                if m.get("copy"):
                    e.update({k: json.loads(json.dumps(self.set.event[k])) for k in ("lang", "target", "translate", "mode", "clearAfter", "terms", "style")})
                self.set.events.append(e)
                M["event"] = e["id"]
            elif c == "open" and any(e["id"] == m["id"] for e in self.set.events):
                M["event"] = m["id"]
            elif c == "delete" and len(self.set.events) > 1:
                self.set.events = [e for e in self.set.events if e["id"] != M["event"]]
                M["event"] = self.set.events[0]["id"]
            self.clear()
            self.config_engine()
        else:
            raise ValueError(tr("Comando desconhecido"))
        self.dirty.set()
        self.set.save()
        self.push_state()

    def style(self, new):
        s = self.set.event["style"]
        ranges = dict(size=(20, 200), outline=(0, 20), shadowX=(-40, 40), shadowY=(-40, 40), shadowBlur=(0, 40), shadowOpacity=(0, 100),
                      boxOpacity=(0, 100), boxPad=(0, 80), margin=(0, 900), lines=(1, 2), width=(30, 100), spacing=(90, 180))
        for k, v in new.items():
            if k in ranges:
                s[k] = max(ranges[k][0], min(ranges[k][1], int(v)))
            elif k in ("color", "color2", "outlineColor", "shadowColor", "boxColor") and re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)):
                s[k] = v
            elif k in ("shadow", "box"):
                s[k] = bool(v)
            elif k == "place" and v in ("cima", "baixo") or k == "align" and v in ("esquerda", "centro", "direita"):
                s[k] = v
            elif k == "font" and v in render.fonts():
                s["font"] = v
                if s["variant"] not in render.fonts()[v]:
                    s["variant"] = next((x for x in ("Bold", "SemiBold", "Regular") if x in render.fonts()[v]), next(iter(render.fonts()[v])))
            elif k == "variant" and v in render.fonts().get(s["font"], {}):
                s["variant"] = v

    async def h_ws(self, r):
        ws = web.WebSocketResponse(heartbeat=10)
        await ws.prepare(r)
        q = asyncio.Queue()
        q.put_nowait(json.dumps(self.snapshot(), ensure_ascii=False))
        q.put_nowait(json.dumps(dict(t="rows", rows=self.rows[-300:]), ensure_ascii=False))
        self.ui.add(q)

        async def pump():
            while True:
                await ws.send_str(await q.get())
        task = asyncio.create_task(pump())
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    await self.command(json.loads(msg.data))
                except (Locked, ValueError) as e:
                    q.put_nowait(json.dumps(dict(t="error", text=str(e)), ensure_ascii=False))
                    q.put_nowait(json.dumps(self.snapshot(), ensure_ascii=False))
                except Exception as e:
                    print("command:", repr(e), flush=True)
                    q.put_nowait(json.dumps(dict(t="error", text=tr("Não consegui fazer essa alteração.")), ensure_ascii=False))
        finally:
            task.cancel()
            self.ui.discard(q)
        return ws

    async def h_lists(self, r):
        # Re-reading the cards closes open streams, so only outside a show.
        refresh = "refresh" in r.query and self.state == "parado"
        if refresh and self.src:
            self.src.close()
            self.src, self.src_key = None, None
        if refresh:
            heard = bool(self.ear)
            self.listen(False)
            await asyncio.sleep(0.7)
        devs = await asyncio.to_thread(audio.devices, refresh)
        outs = await asyncio.to_thread(audio.devices, False, "output")
        if refresh:
            self.source()
            self.listen(heard)
        fonts = await asyncio.to_thread(render.fonts)
        return web.json_response(dict(devices=devs, outputs=outs, ips=addresses(), fonts={k: list(v) for k, v in sorted(fonts.items(), key=lambda x: (x[0] != render.OWN, x[0].lower()))}))

    async def h_ui(self, r):
        return web.json_response(dict(ui=self.set.machine["ui"]))

    async def h_disk(self, r):
        def size():
            seen, total = set(), 0
            for name in (".venv", "ferramentas", "modelos"):
                for base, _, files in os.walk(HERE.parent / name):
                    for f in files:
                        try:
                            st = os.lstat(os.path.join(base, f))
                        except OSError:
                            continue
                        # The installer links files instead of copying them: count each once.
                        if st.st_nlink < 2 or (st.st_dev, st.st_ino) not in seen:
                            seen.add((st.st_dev, st.st_ino))
                            total += st.st_size
            return total
        return web.json_response(dict(bytes=await asyncio.to_thread(size)))

    async def h_sessions(self, r):
        return web.json_response(await asyncio.to_thread(store.sessions))

    async def h_session(self, r):
        try:
            head, rows = await asyncio.to_thread(store.load, r.match_info["id"])
        except KeyError:
            raise web.HTTPNotFound()
        return web.json_response(dict(head=head, rows=rows))

    async def h_export(self, r):
        sid = r.match_info["id"]
        if sid == "atual":
            got = [s["id"] for s in store.sessions()] if not self.script else [self.script.id]
            if not got:
                raise web.HTTPNotFound()
            sid = got[0]
        try:
            name, body = await asyncio.to_thread(store.export, sid, r.match_info["kind"])
        except KeyError:
            raise web.HTTPNotFound()
        from urllib.parse import quote
        return web.Response(body=body, content_type="application/octet-stream",
                            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    def build(self):
        ok = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

        @web.middleware
        async def local_only(r, handler):
            # Other web pages open on this computer must not control the show.
            origin = r.headers.get("Origin")
            if r.host not in ok or (origin and origin.removeprefix("http://") not in ok):
                raise web.HTTPForbidden()
            resp = await handler(r)
            if not resp.prepared:
                resp.headers.setdefault("Cache-Control", "no-store")
            return resp
        a = self.main = web.Application(middlewares=[local_only])
        a.add_routes([web.get("/", lambda r: web.FileResponse(HERE / "ui/index.html")), web.get("/ws", self.h_ws),
                      web.get("/legendas/{content}", self.h_out), web.get("/ws/out/{channel}", self.h_out_ws),
                      web.get("/api/lists", self.h_lists), web.get("/api/sessions", self.h_sessions), web.get("/api/disk", self.h_disk),
                      web.get("/api/ui", self.h_ui),
                      web.get("/api/sessions/{id}", self.h_session), web.get("/api/export/{id}/{kind}", self.h_export),
                      web.static("/ui", HERE / "ui")])
        return a


def quiet_loop(loop, context):
    # Windows reports every closed browser tab as an error here. It is not one.
    if not isinstance(context.get("exception"), (ConnectionResetError, ConnectionAbortedError)):
        loop.default_exception_handler(context)


async def main():
    asyncio.get_running_loop().set_exception_handler(quiet_loop)
    port = next(p for p in range(int(os.environ.get("CAPSHOW_PORT", 8710)), 8800) if p != 8711 and free(p))
    app = App(port)
    runner = web.AppRunner(app.build(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    (store.DATA / "porta.txt").write_text(str(port))
    print("CAPSHOW", port, flush=True)
    app.source()
    app.dirty.set()
    try:
        app.apply_ndi()
        await app.apply_web()
        await app.find_decks()
        app.apply_room()
        app.apply_mix()
        app.apply_voice()
        app.apply_mix()
    except Exception as e:
        print("outputs:", repr(e), flush=True)
    await asyncio.gather(app.engine_loop(), app.meter_loop(), app.translation_loop(), app.draw_loop(), app.update_loop())


def free(port):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


if __name__ == "__main__":
    if sys.stdout is None or os.environ.get("CAPSHOW_LOG"):  # pythonw has no console
        store.DATA.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(store.DATA / "app.log", "a", encoding="utf-8", buffering=1)
    asyncio.run(main())
