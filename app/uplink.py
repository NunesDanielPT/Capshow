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
        self.info = dict(state="a ligar", msg="", name="", sound="", people=None)
        self.loop = asyncio.new_event_loop()
        self.session, self.rows, self.shown = dict(t="session", live=False), {}, True
        self.out, self.ws, self.welcome = None, None, None
        self.want_sound, self.blocks, self.sound_task = False, None, None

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
        """From the desk, every 20 ms."""
        self.call(self.hear, block)

    def set_sound(self, on):
        def do():
            self.want_sound = on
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
                        msg = {401: tr("A plataforma recusou a chave."), 403: tr("A plataforma recusou a chave."), 404: tr("Esta sala não existe na plataforma.")}.get(
                            e.status, tr("A plataforma respondeu com o erro {n}.", n=e.status))
                    except (aiohttp.ClientError, OSError, asyncio.TimeoutError):
                        msg = tr("Sem ligação à plataforma. A tentar de novo.")
                    finally:
                        self.out = None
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
                    await ws.send_str(json.dumps(await self.out.get(), ensure_ascii=False))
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

    # ---------- sound, by WebRTC (WHIP) ----------
    def hear(self, block):
        q = self.blocks
        if q is not None:
            if q.qsize() > 10:  # never let delay build up
                while q.qsize() > 3:
                    q.get_nowait()
            q.put_nowait(block)

    def apply_sound(self):
        if self.want_sound and self.out is not None and not self.sound_task:
            self.sound_task = asyncio.ensure_future(self.send_sound())
        elif not self.want_sound and self.sound_task:
            asyncio.ensure_future(self.stop_sound())

    async def stop_sound(self):
        task, self.sound_task = self.sound_task, None
        if task:
            task.cancel()
            await asyncio.wait([task], timeout=4)
        self.tell(sound="")

    async def send_sound(self):
        wait = 1
        while True:
            began = time.monotonic()
            try:
                await self.whip()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print("platform sound:", repr(e)[:300], flush=True)
            self.tell(sound="erro")
            wait = 1 if time.monotonic() - began > 20 else min(wait * 2, 10)
            await asyncio.sleep(wait)

    async def whip(self):
        """One WebRTC session. Returns when it breaks."""
        import aiohttp
        from aiortc import MediaStreamTrack, RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
        from av import AudioFrame
        w, up = self.welcome, self
        url = urljoin(self.url + "/", w.get("whip") or "whip")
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
                a = await up.blocks.get()
                f = AudioFrame.from_ndarray((np.clip(a, -1, 1) * 32767).astype(np.int16).reshape(1, -1), format="s16", layout="stereo")
                f.sample_rate, f.pts, f.time_base = 48000, self.at, fractions.Fraction(1, 48000)
                self.at += len(a)
                return f
        pc, broken, place = RTCPeerConnection(RTCConfiguration(iceServers=ice)), asyncio.Event(), None
        self.blocks, track = asyncio.Queue(), Desk()

        @pc.on("connectionstatechange")
        async def changed():
            if pc.connectionState == "connected":
                self.tell(sound="ligado")
            elif pc.connectionState in ("failed", "closed", "disconnected"):
                broken.set()
        try:
            pc.addTransceiver(track, direction="sendonly")
            await pc.setLocalDescription(await pc.createOffer())
            async with self.http.post(url, data=pc.localDescription.sdp, headers={**head, "Content-Type": "application/sdp"}, timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status not in (200, 201):
                    raise ConnectionError(f"WHIP {r.status}")
                answer = await r.text()
                if r.headers.get("Location"):
                    place = urljoin(str(r.url), r.headers["Location"])
            await pc.setRemoteDescription(RTCSessionDescription(answer, "answer"))
            for _ in range(20):
                if pc.connectionState == "connected" or broken.is_set():
                    break
                await asyncio.sleep(1)
            else:
                raise ConnectionError("no media path")
            await broken.wait()
        finally:
            self.blocks = None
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
