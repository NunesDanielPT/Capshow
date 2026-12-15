"""Runs an installed CAPSHOW with the real models and synthetic speech, start to finish.

python tests/e2e.py APP_DIR WORK_DIR
"""
import asyncio
import functools
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import aiohttp

APP, WORK = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engine-bench/app"))
TEXT = {
    "pt": ("pt/pt_PT/tugão/medium/pt_PT-tugão-medium.onnx", [
        "Bom dia a todos e bem-vindos a este encontro.",
        "Hoje vamos falar sobre o futuro do trabalho e sobre a forma como a tecnologia está a mudar as nossas empresas.",
        "Depois da pausa para o almoço, teremos uma conversa com os nossos convidados.",
        "Peço a todos que desliguem o som dos telemóveis durante a sessão."]),
    "en": ("en/en_GB/alan/medium/en_GB-alan-medium.onnx", [
        "Good morning everyone and welcome to this event.",
        "Today we are going to talk about the future of work and how technology is changing our companies.",
        "After the lunch break we will have a conversation with our guests."]),
}


def wer(ref, hyp):
    clean = lambda t: "".join(c if c.isalnum() else " " for c in t.lower()).split()
    r, h = clean(ref), clean(hyp)
    row = list(range(len(h) + 1))
    for i, a in enumerate(r, 1):
        d, row[0] = row[0], i
        for j, b in enumerate(h, 1):
            d, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, d + (a != b))
    return 100 * row[-1] / len(r)


def speech():
    from huggingface_hub import hf_hub_download
    for lang, (voice, lines) in TEXT.items():
        hf_hub_download("rhasspy/piper-voices", voice + ".json")
        model, parts = hf_hub_download("rhasspy/piper-voices", voice), []
        for i, t in enumerate(lines):
            (WORK / "t.txt").write_text(t, encoding="utf-8")
            f = WORK / f"{lang}{i}.wav"
            subprocess.run([sys.executable, "-m", "piper", "-m", model, "-f", str(f), "-i", str(WORK / "t.txt")], check=True)
            with wave.open(str(f)) as w:
                p = w.getparams()
                parts += [w.readframes(w.getnframes()), b"\0" * (p.framerate * 2 * 3 // 2)]
        with wave.open(str(WORK / f"{lang}.wav"), "wb") as w:
            w.setparams(p)
            w.writeframes(b"".join(parts) + b"\0" * (p.framerate * 2 * 4))


async def main():
    env = dict(os.environ, CAPSHOW_DATA=str(WORK / "dados"), HF_HUB_OFFLINE="1", HF_HOME=str(APP / "modelos"), CAPSHOW_RENEW="8")
    server = subprocess.Popen([sys.executable, str(APP / "app/server.py")], env=env)
    files = http.server.ThreadingHTTPServer(("127.0.0.1", 9920), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WORK)))
    threading.Thread(target=files.serve_forever, daemon=True).start()
    bad = []
    try:
        async with aiohttp.ClientSession() as s:
            for _ in range(60):
                await asyncio.sleep(1)
                if (WORK / "dados/porta.txt").exists():
                    break
            base = "http://127.0.0.1:" + (WORK / "dados/porta.txt").read_text()
            ws, st, log = await s.ws_connect(base + "/ws"), {}, []

            async def listen():
                async for m in ws:
                    d = json.loads(m.data)
                    if d["t"] == "state":
                        st.update(d)
                    elif d["t"] == "error":
                        log.append(d["text"])
                    elif d["t"] == "meter" and d["lag"]:
                        st["lag"] = max(st.get("lag", 0), d["lag"])
            asyncio.create_task(listen())
            t0 = time.time()
            while st.get("engine", {}).get("state") != "ready":
                await asyncio.sleep(1)
                if time.time() - t0 > 600 or st.get("engine", {}).get("state") == "error":
                    raise SystemExit(f"engine: {st.get('engine')} {(WORK / 'dados/motor.log').read_text(errors='replace')[-3000:]}")
            print("engine ready in", round(time.time() - t0), "s", st["engine"])
            cmd = lambda c, **m: ws.send_json(dict(c=c, **m))
            await cmd("ndi", on=True, content="ambos")
            await cmd("web", on=True, ip="127.0.0.1")
            lists = await (await s.get(base + "/api/lists")).json()
            print("devices", lists["devices"], "fonts", len(lists["fonts"]))
            for lang, (_, lines) in TEXT.items():
                await cmd("event", lang=lang)
                await cmd("audio", kind="stream", url=f"http://127.0.0.1:9920/{lang}.wav")
                await asyncio.sleep(1)
                st["lag"] = 0
                await cmd("live")
                pictures = []
                out = await s.ws_connect("http://127.0.0.1:8711/ws/out/ambos")

                async def watch():
                    async for m in out:
                        pictures.append(len(m.data))
                asyncio.create_task(watch())
                with wave.open(str(WORK / f"{lang}.wav")) as w:
                    length = w.getnframes() / w.getframerate()
                await asyncio.sleep(length + 4)  # the recording must end, not start again
                if lang == "pt":
                    ndi(bad)
                await cmd("audio", kind="device")
                await cmd("stop")
                for _ in range(90):
                    await asyncio.sleep(1)
                    if st["state"] == "parado":
                        break
                await out.close()
                sid = (await (await s.get(base + "/api/sessions")).json())[0]["id"]
                rows = (await (await s.get(f"{base}/api/sessions/{sid}")).json())["rows"]
                rate = wer(" ".join(lines), " ".join(r["text"] for r in rows))
                print(f"\n{lang}: {rate:.1f}% wrong, largest delay {st['lag']} s, pictures {len(pictures)}, warn {st['warn']!r}")
                for r in rows:
                    print(f"  [{r['hora']}] {r['text']}\n             {r.get('tr')}")
                bad += [f"{lang} wer {rate}"] * (rate > 20) + [f"{lang} untranslated"] * (not rows or any(not r.get("tr") for r in rows))
                bad += [f"{lang} no pictures"] * (sum(x > 4 for x in pictures) < 5)
            print("refused while live:", log)
            bad += ["audio was not locked"] * (not any("bloqueado" in x for x in log))
            for kind in ("txt", "csv", "srt-original", "srt-traducao"):
                body = await (await s.get(f"{base}/api/export/atual/{kind}")).read()
                bad += [kind] * (len(body) < 100)
            print("disk", await (await s.get(base + "/api/disk")).json())
    finally:
        server.kill()
    print("problems:", bad)
    sys.exit(bool(bad))


def ndi(bad):
    """Receive our own source, like vMix would."""
    import numpy as np
    from cyndilib.finder import Finder
    from cyndilib.receiver import ReceiveFrameType, Receiver
    from cyndilib.video_frame import VideoRecvFrame
    from cyndilib.wrapper.ndi_recv import RecvBandwidth, RecvColorFormat
    with Finder() as f:
        f.wait_for_sources(10)
        names = [n for n in f.get_source_names() if "CAPSHOW" in n]
        if not names:
            bad.append("ndi source not found")
            return
        r = Receiver(color_format=RecvColorFormat.BGRX_BGRA, bandwidth=RecvBandwidth.highest)
        v = VideoRecvFrame()
        r.set_video_frame(v)
        r.set_source(f.get_source(names[0]))
        end, n = time.time() + 5, 0
        while time.time() < end:
            if r.receive(ReceiveFrameType.recv_video, 200) == ReceiveFrameType.recv_video:
                n, last = n + 1, np.array(v)  # reading frees the slot for the next frame
        print("ndi", names, n, "frames in 5 s", v.get_resolution())
        bad += ["ndi frames"] * (n < 60)


if __name__ == "__main__":
    WORK.mkdir(parents=True, exist_ok=True)
    speech()
    asyncio.run(main())
