"""A tiny event platform for the tests: one room, as docs/PLATFORM.md describes.

Run by itself (python tests/platform_in.py PORT) it is also an example of the receiving side.
"""
import asyncio
import json
import sys
import time

import numpy as np
from aiohttp import web
from aiortc import RTCPeerConnection, RTCSessionDescription

KEY = "chave-de-teste"


class Platform:
    def __init__(self):
        self.got, self.phrases, self.sessions, self.sound, self.ws, self.pcs = [], {}, [], [], None, {}
        self.deleted, self.floor, self.split, self.inline = 0, [], True, False
        self.decoders = {}

    def allowed(self, r):
        if r.headers.get("Authorization") != "Bearer " + KEY:
            raise web.HTTPUnauthorized()
        if r.match_info["room"] != "sala-1":
            raise web.HTTPNotFound()

    async def captions(self, r):
        self.allowed(r)
        ws = self.ws = web.WebSocketResponse(heartbeat=10)
        await ws.prepare(r)
        hello = await ws.receive_json()
        assert hello["t"] == "hello" and hello["v"] == 1
        await ws.send_json(dict(t="welcome", v=1, name="Sala 1", **(dict(sound="ws") if self.inline else dict(whipFloor=f"/api/{r.match_info['room']}/floor/whip") if self.split else {})))
        await ws.send_json(dict(t="people", n=12))
        async for m in ws:
            if isinstance(m.data, bytes):
                self.unpack(m.data)
                continue
            d = json.loads(m.data)
            self.got.append(d)
            if d["t"] == "phrase":
                self.phrases[d["session"], d["id"]] = d
            if d["t"] == "session":
                self.sessions.append(d)
        return ws

    def unpack(self, b):
        """Sound on the same connection: one byte (1 floor, 0 translation) and an Opus packet."""
        import av
        if b[0] not in self.decoders:
            self.decoders[b[0]] = av.CodecContext.create("libopus", "r")
            self.decoders[b[0]].sample_rate = 48000
            self.decoders[b[0]].layout = "mono"
        for f in self.decoders[b[0]].decode(av.Packet(b[1:])):
            a = f.to_ndarray().reshape(-1)
            a = (a * 32768 if a.dtype.kind == "f" else a).astype(float)
            (self.floor if b[0] else self.sound).append((time.time(), 0, a))

    async def whip(self, r):
        self.allowed(r)
        pc = RTCPeerConnection()
        n = str(len(self.pcs) + 1)
        self.pcs[n] = pc

        into = self.floor if "/floor/" in r.path else self.sound

        @pc.on("track")
        def track(t):
            async def hear():
                try:
                    while True:
                        f = await t.recv()
                        into.append((time.time(), f.pts, f.to_ndarray().reshape(-1, len(f.layout.channels))[:, 0].copy()))
                except Exception:
                    pass
            asyncio.ensure_future(hear())
        await pc.setRemoteDescription(RTCSessionDescription(await r.text(), "offer"))
        await pc.setLocalDescription(await pc.createAnswer())
        return web.Response(status=201, text=pc.localDescription.sdp, content_type="application/sdp", headers={"Location": f"{r.path}/{n}"})

    async def whip_end(self, r):
        self.allowed(r)
        self.deleted += 1
        await self.pcs[r.match_info["n"]].close()
        return web.Response()

    async def start(self, port):
        a = web.Application()
        a.add_routes([web.get("/api/{room}/capshow", self.captions), web.post("/api/{room}/whip", self.whip), web.post("/api/{room}/floor/whip", self.whip), web.delete("/api/{room}/whip/{n}", self.whip_end), web.delete("/api/{room}/floor/whip/{n}", self.whip_end)])
        self.runner = web.AppRunner(a)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", port, reuse_address=True).start()

    def heard(self, sound=None):
        """(seconds, peak, samples lost on the way)"""
        sound = self.sound if sound is None else sound
        if not sound:
            return 0, 0, 0
        pts = [p for _, p, _ in sound]
        steps = np.diff(pts)
        return sum(len(a) for _, _, a in sound) / 48000, float(max(np.abs(a).max() for _, _, a in sound) / 32768), int((steps[steps > 0] - 960).sum())


if __name__ == "__main__":
    async def main():
        p = Platform()
        await p.start(int(sys.argv[1]))
        while True:
            await asyncio.sleep(2)
            print(len(p.phrases), "phrases", p.heard(), p.got[-1:], flush=True)
    asyncio.run(main())
