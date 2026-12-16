"""Sends captions and sound to an event platform on the internet. The format is in docs/PLATFORM.md.

It has its own thread and event loop: a bad connection must never be felt by captions or other outputs.
CAPSHOW always calls out, so the venue's network needs no open ports.
"""
import asyncio
import fractions
import ipaddress
import json
import re
import threading
import time
from urllib.parse import urljoin, urlsplit

import numpy as np

from i18n import tr

KEEP = 300  # phrases sent again after a reconnection


def check(url):
    """A clean room address, or ValueError with something the user can act on."""
    url = url.strip().rstrip("/")
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError(tr("O endereço da sala começa por https://"))
    if u.scheme == "http":
        try:
            near = ipaddress.ip_address(u.hostname).is_private
        except ValueError:
            near = u.hostname == "localhost"
        if not near:  # the key would travel in the open
            raise ValueError(tr("Na internet, o endereço tem de começar por https://"))
    return url


class Refused(Exception):
    pass


class Uplink(threading.Thread):
    """`status(self, dict)` is called from this thread whenever something changes."""

    def __init__(self, url, key, version, status):
        super().__init__(daemon=True)
        self.url, self.key, self.version, self.status = url, key, version, status
        self.info = dict(state="a ligar", msg="", name="", sound="", why="", people=None)
        self.loop = asyncio.new_event_loop()
        self.session, self.rows, self.shown = dict(t="session", live=False), {}, True
        self.out, self.ws, self.welcome = None, None, None
        # "both" keeps what was said (floor) and the translation apart, so each phone picks one.
        self.voice, self.encoders = True, {}
        self.want_sound, self.blocks, self.sound_tasks, self.state = False, {}, {}, {}

    # ---------- called from the app ----------
    def call(self, fn, *a):
        try:
            self.loop.call_soon_threadsafe(fn, *a)
        except RuntimeError:
            pass  # already closed

    def begin(self, session, rows=()):
        def do():
            self.session, self.rows = dict(session, t="session", live=True), {r["id"]: r for r in rows}
            self.post(self.session)
            for r in self.rows.values():
                self.post(r)
        self.call(do)

    def change(self, session):
        """Another language in the middle of a session: the platform decides again what the floor is."""
        def do():
            self.session = dict(session, t="session", live=True)
            self.post(self.session)
        self.call(do)

    def end(self):
        def do():
            self.session = dict(self.session, live=False)
            self.post(self.session)
        self.call(do)

    def phrase(self, row):
        def do():
            self.rows[row["id"]] = row
            while len(self.rows) > KEEP:
                self.rows.pop(next(iter(self.rows)))
            self.post(row)
        self.call(do)

    def live(self, row):
        self.call(self.post, row)

    def clear(self):
        self.call(self.post, dict(t="clear"))

    def show(self, on):
        def do():
            if on != self.shown:
                self.shown = on
                self.post(dict(t="show", on=on))
        self.call(do)

    def sound(self, block):
        """From the desk, every 20 ms: one block, or the pair (floor, translation)."""
        self.call(self.hear, block)

    def set_sound(self, mode, voice=True):
        """False, "one" or "both". Without a voice there is no translation to hear, so none is sent."""
        def do():
            self.want_sound, self.voice = mode, voice or mode == "one"
            self.apply_sound()
        self.call(do)

    def close(self):
        self.call(lambda: self.main.cancel())

    # ---------- own thread ----------
    def run(self):
        asyncio.set_event_loop(self.loop)
        self.main = self.loop.create_task(self.forever())
        try:
            self.loop.run_until_complete(self.main)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print("platform:", repr(e), flush=True)
            self.tell(state="erro", msg=tr("O envio para a plataforma parou: {x}", x=type(e).__name__))
        finally:
            for t in asyncio.all_tasks(self.loop):
                t.cancel()
            self.loop.run_until_complete(asyncio.sleep(0.05))
            self.loop.close()

    def tell(self, **k):
        new = {**self.info, **k}
        if new != self.info:
            self.info = new
            self.status(self, dict(new))

    def post(self, msg):
        if self.out is not None:
            self.out.put_nowait(msg)

    async def forever(self):
        import aiohttp
        wait = 1
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=8)) as self.http:
            try:
                while True:
                    began = time.monotonic()
                    try:
                        await self.talk()
                        msg = tr("A ligação à plataforma caiu. A tentar de novo.")
                    except Refused as e:
                        msg = str(e)
                    except aiohttp.WSServerHandshakeError as e:
                        msg = {401: tr("A plataforma recusou a chave."), 403: tr("A plataforma recusou a chave."), 404: tr("A plataforma não encontra esta sala. Confirma o endereço e o “Websockets Support” no proxy do site.")}.get(
                            e.status, tr("A plataforma respondeu com o erro {n}.", n=e.status))
                    except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
                        msg = tr("Sem ligação à plataforma. A tentar de novo.")
                    finally:
                        self.out = None
                        self.encoders = {}
                        await self.stop_sound()
                    self.tell(state="erro", msg=msg, people=None)
                    wait = 1 if time.monotonic() - began > 20 else min(wait * 2, 10)
                    await asyncio.sleep(wait)
            finally:
                await self.stop_sound()

    async def talk(self):
        head = {"Authorization": "Bearer " + self.key} if self.key else {}
        async with self.http.ws_connect(self.url + "/capshow", headers=head, heartbeat=10, max_msg_size=1 << 20) as ws:
            await ws.send_json(dict(t="hello", v=1, app="CAPSHOW", version=self.version))
            try:
                m = await asyncio.wait_for(ws.receive(), 8)
                first = json.loads(m.data) if isinstance(m.data, str) else {}
            except (asyncio.TimeoutError, ValueError):
                first = {}
            if first.get("t") == "error":
                raise Refused(str(first.get("text", ""))[:200])
            if first.get("t") != "welcome":
                raise Refused(tr("Este endereço não é de uma sala da plataforma."))
            self.welcome = first
            # Everything the platform needs to be up to date, then what is new. Same id = same phrase.
            self.out = asyncio.Queue()
            for x in (self.session, *self.rows.values(), dict(t="show", on=self.shown)):
                self.post(x)
            self.tell(state="ligada", msg="", name=str(first.get("name", ""))[:80])
            self.apply_sound()

            async def pump():
                while True:
                    x = await self.out.get()
                    await (ws.send_bytes(x) if isinstance(x, bytes) else ws.send_str(json.dumps(x, ensure_ascii=False)))
            task = asyncio.create_task(pump())
            try:
                async for m in ws:
                    try:
                        d = json.loads(m.data) if isinstance(m.data, str) else {}
                    except ValueError:
                        continue
                    if d.get("t") == "people" and isinstance(d.get("n"), int):
                        self.tell(people=d["n"])
                    elif d.get("t") == "error":
                        raise Refused(str(d.get("text", ""))[:200])
            finally:
                task.cancel()

    # ---------- sound ----------
    @property
    def inline(self):
        """The platform takes the sound on this same connection: no other server, no open ports."""
        return self.out is not None and self.welcome.get("sound") == "ws"

    def pack(self, name, a):
        """Opus, mono, 60 ms at a time: one byte for the sound (1 floor, 0 translation) and the packet."""
        import av
        if name not in self.encoders:
            c = av.CodecContext.create("libopus", "w")
            c.sample_rate, c.layout, c.format, c.bit_rate, c.options = 48000, "mono", "s16", 40000, {"application": "audio", "frame_duration": "60"}
            self.encoders[name] = dict(c=c, parts=[], at=0)
        e = self.encoders[name]
        e["parts"].append(a.mean(axis=1))
        if len(e["parts"]) < 3:
            return
        f = av.AudioFrame.from_ndarray((np.clip(np.concatenate(e["parts"]), -1, 1) * 32767).astype(np.int16)[None], format="s16", layout="mono")
        f.sample_rate, f.pts = 48000, e["at"]
        e["parts"], e["at"] = [], e["at"] + f.samples
        for p in e["c"].encode(f):
            if self.out.qsize() < 60:  # a slow network loses sound, never captions
                self.out.put_nowait(bytes([name == "floor"]) + bytes(p))

    def hear(self, block):
        for name, a in zip(("floor", "main"), block) if isinstance(block, list) else (("main", block),):
            if self.inline:
                if self.want_sound and (name == "floor" or self.voice):
                    self.pack(name, a)
                continue
            q = self.blocks.get(name)
            if q is not None:
                if q.qsize() > 10:  # never let delay build up
                    while q.qsize() > 3:
                        q.get_nowait()
                q.put_nowait(a)

    def apply_sound(self):
        want = set()
        if self.want_sound and self.out is not None and not self.inline:  # otherwise by WebRTC (WHIP)
            want = {"main", "floor"} if self.want_sound == "both" and self.welcome.get("whipFloor") else {"main"}
        for name in want - set(self.sound_tasks):
            self.sound_tasks[name] = asyncio.ensure_future(self.send_sound(name))
        if set(self.sound_tasks) - want:
            asyncio.ensure_future(self.stop_sound(set(self.sound_tasks) - want))
        self.sum_up()

    async def stop_sound(self, names=None):
        tasks = [self.sound_tasks.pop(n) for n in list(self.sound_tasks) if names is None or n in names]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=4)
        self.sum_up()

    def sum_up(self):
        """One state for the operator: good only when every sound arrives."""
        now = [self.state.get(n, ("", "")) for n in self.sound_tasks]
        bad = next((w for x, w in now if x == "erro"), None)
        if self.inline:
            self.tell(sound="ligado" if self.want_sound else "", why="")
        elif self.out is None or not now:
            self.tell(sound="", why="")
        elif bad is not None:
            self.tell(sound="erro", why=bad)
        else:
            alone = self.want_sound == "both" and not self.welcome.get("whipFloor")
            self.tell(sound="ligado" if all(x == "ligado" for x, _ in now) else "", why=tr("Esta plataforma só recebe o tradutor, sem o floor.") if alone else "")

    def mark(self, name, state, why=""):
        self.state[name] = (state, why)
        self.sum_up()

    async def send_sound(self, name):
        wait = 1
        try:
            while True:
                began, why = time.monotonic(), ""
                try:
                    await self.whip(name)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    print(f"platform sound ({name}):", repr(e)[:300], flush=True)
                    why = str(e) if isinstance(e, Refused) else ""
                self.mark(name, "erro", why or tr("O som não está a chegar à plataforma. A tentar de novo."))
                wait = 1 if time.monotonic() - began > 20 else min(wait * 2, 10)
                await asyncio.sleep(wait)
        finally:
            self.state.pop(name, None)

    async def whip(self, name):
        """One WebRTC session. Returns when it breaks."""
        import aiohttp
        from aiortc import MediaStreamTrack, RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
        from av import AudioFrame
        w = self.welcome
        url = urljoin(self.url + "/", w.get("whipFloor" if name == "floor" else "whip") or "whip")
        # The room's key is only for the room's own address. Another media server needs its own.
        same = urlsplit(url)[:2] == urlsplit(self.url)[:2]
        key = w.get("whipKey") or (self.key if same else "")
        check(url)
        head = {"Authorization": "Bearer " + key} if key else {}
        ice = [RTCIceServer(urls=i["urls"], username=i.get("username"), credential=i.get("credential")) for i in w.get("ice", []) if isinstance(i, dict) and i.get("urls")]

        class Desk(MediaStreamTrack):
            kind = "audio"
            at = 0

            async def recv(self):
                a = await blocks.get()
                f = AudioFrame.from_ndarray((np.clip(a, -1, 1) * 32767).astype(np.int16).reshape(1, -1), format="s16", layout="stereo")
                f.sample_rate, f.pts, f.time_base = 48000, self.at, fractions.Fraction(1, 48000)
                self.at += len(a)
                return f
        pc, broken, place = RTCPeerConnection(RTCConfiguration(iceServers=ice)), asyncio.Event(), None
        blocks, track = asyncio.Queue(), Desk()
        self.blocks[name] = blocks

        @pc.on("connectionstatechange")
        async def changed():
            if pc.connectionState == "connected":
                self.mark(name, "ligado")
            elif pc.connectionState in ("failed", "closed", "disconnected"):
                broken.set()
        try:
            pc.addTransceiver(track, direction="sendonly")
            await pc.setLocalDescription(await pc.createOffer())
            async with self.http.post(url, data=pc.localDescription.sdp, headers={**head, "Content-Type": "application/sdp"}, timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status not in (200, 201):
                    print(f"platform sound ({name}): {r.status} from {url}", flush=True)
                    raise Refused({404: tr("A plataforma não tem o servidor de som ligado."), 405: tr("A plataforma não tem o servidor de som ligado."),
                                   401: tr("O servidor de som recusou a chave."), 403: tr("O servidor de som recusou a chave.")}.get(
                                       r.status, tr("O servidor de som respondeu com o erro {n}.", n=r.status)))
                answer = await r.text()
                if r.headers.get("Location"):
                    place = urljoin(str(r.url), r.headers["Location"])
            await pc.setRemoteDescription(RTCSessionDescription(answer, "answer"))
            for _ in range(20):
                if pc.connectionState == "connected" or broken.is_set():
                    break
                await asyncio.sleep(1)
            else:
                raise Refused(tr("O som não passa na rede: falta abrir a porta UDP do servidor de som, ou este local bloqueia-a."))
            await broken.wait()
        finally:
            if self.blocks.get(name) is blocks:
                del self.blocks[name]
            track.stop()
            await pc.close()
            if place:
                try:
                    async with self.http.delete(place, headers=head if urlsplit(place)[:2] == urlsplit(url)[:2] else {}, timeout=aiohttp.ClientTimeout(total=2)):
                        pass
                except Exception:
                    pass  # it notices by itself


def room(s):
    """Same room, whatever the user pasted around it."""
    return re.sub(r"/capshow$", "", s.strip().rstrip("/"))
