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
sys.path.insert(0, str(APP / "app"))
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
    env = dict(os.environ, CAPSHOW_DATA=str(WORK / "dados"), HF_HUB_OFFLINE="1", HF_HOME=str(APP / "modelos"), CAPSHOW_RENEW="8", CAPSHOW_VERSION="0.1.0")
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
            cable_out = next((d["name"] for d in lists["outputs"] if "VB-Audio" in d["name"]), None)
            cable_in = next((d["name"] for d in lists["devices"] if "VB-Audio" in d["name"]), None)
            print("cable", cable_out, "->", cable_in)
            for pack in ("es", "voz"):
                await cmd("pack", do="install", id=pack)
                await asyncio.sleep(2)
                for _ in range(400):
                    if st["pack"]["state"] in ("pronta", "falhou"):
                        break
                    await asyncio.sleep(1)
                print("pack", pack, st["pack"]["state"], "| log:", *st["pack"]["log"][-4:], sep="\n   ")
                bad += [f"pack {pack}"] * (st["pack"]["state"] != "pronta")
            if cable_out and cable_in:
                # Sound goes out to the cable and comes back as an input card.
                await cmd("audio", kind="stream", url="http://127.0.0.1:9920/en.wav")
                await cmd("listen", device=cable_out, on=True, volume=100, src="input")
                heard = await asyncio.to_thread(record, cable_in, 5)
                print("listening through", st["listen"], "peak", heard)
                bad += ["listen"] * (heard < 0.02 or not st["listen"]["on"])
                await cmd("gain", db=-60)
                await asyncio.sleep(1)
                bad += ["gain limit"] * (st["machine"]["audio"]["gain"] != -30)
                await cmd("gain", db=0)
                await cmd("listen", on=False)
                await cmd("audio", kind="device", device=cable_in, channels=[0, 1])
                await asyncio.sleep(3)
                print("card input", st["source"])
                bad += ["card input"] * (not st["source"]["ok"])
                await cmd("mix", ch="card", device=cable_out, src="voice", db=0, on=True)
                await cmd("voice", name="en-mulher", on=True)
                for _ in range(90):
                    await asyncio.sleep(1)
                    if st["voice"]["state"] != "loading":
                        break
                print("voice", st["voice"])
                bad += ["voice"] * (st["voice"]["state"] != "ready" or bool(st["voice"]["msg"]))
            elif "--cable" in sys.argv:
                bad.append("no virtual cable")
            await cmd("update")
            for _ in range(60):
                await asyncio.sleep(1)
                if st["update"]["state"] not in ("nova", "a descarregar"):
                    break
            print("update", st["update"])
            bad += ["update"] * (st["update"]["state"] != "pronta")
            for out in ("ndi", "web"):
                await cmd("mix", ch=out, src="master", on=True)
            for lang, (_, lines) in TEXT.items():
                await cmd("event", lang=lang, target="es" if lang == "pt" else "pt")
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
                sound = []
                air = await s.ws_connect("http://127.0.0.1:8711/ws/som")

                async def hear():
                    import numpy as np
                    async for m in air:
                        sound.append(int(np.abs(np.frombuffer(m.data, "<i2").astype(int)).max()))
                asyncio.create_task(hear())
                spoken = asyncio.create_task(asyncio.to_thread(record, cable_in, 25)) if cable_in and lang == "en" else None
                with wave.open(str(WORK / f"{lang}.wav")) as w:
                    length = w.getnframes() / w.getframerate()
                # NDI is measured while someone speaks: after the recording there is only silence.
                seen = asyncio.create_task(asyncio.to_thread(ndi, bad)) if lang == "pt" else None
                await asyncio.sleep(length + 4)  # the recording must end, not start again
                if seen:
                    await seen
                await cmd("audio", kind="device")
                if spoken:
                    peak = await spoken
                    print("spoken translation peak", peak, st["voice"])
                    bad += ["no speech"] * (peak < 0.02)
                await cmd("stop")
                for _ in range(90):
                    await asyncio.sleep(1)
                    if st["state"] == "parado":
                        break
                await out.close()
                await air.close()
                print("web sound", len(sound), "packets, peak", max(sound or [0]))
                bad += ["web sound"] * (len(sound) < 200 or max(sound or [0]) < 3000)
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


def record(name, seconds):
    """Loudest sample heard on an input card."""
    import audio
    import numpy as np
    top = [0.0]

    def make(i, c, r):
        import sounddevice as sd
        return sd.InputStream(device=i, channels=c, samplerate=r, dtype="float32", callback=lambda d, n, t, f: top.__setitem__(0, max(top[0], float(np.abs(d).max()))))
    s, _, _ = audio.open_card(name, "input", make)
    time.sleep(seconds)
    s.close()
    return round(top[0], 3)


def ndi(bad):
    """Receive our own source, like vMix would."""
    import numpy as np
    from cyndilib.audio_frame import AudioRecvFrame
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
        au = AudioRecvFrame()
        r.set_audio_frame(au)
        r.set_source(f.get_source(names[0]))
        end, n, loud, got = time.time() + 5, 0, 0.0, 0
        while time.time() < end:
            kind = r.receive(ReceiveFrameType.recv_video | ReceiveFrameType.recv_audio, 200)
            if kind == ReceiveFrameType.recv_audio:
                a = np.zeros((au.num_channels, au.num_samples), np.float32)
                au.fill_read_data(a)
                got, loud = got + a.shape[1], max(loud, float(np.abs(a).max()))
            if kind == ReceiveFrameType.recv_video:
                n, last = n + 1, np.array(v)  # reading frees the slot for the next frame
        print("ndi", names, n, "frames in 5 s", v.get_resolution())
        print("ndi sound", round(got / 48000, 2), "s, peak", round(loud, 3))
        bad += ["ndi frames"] * (n < 60) + ["ndi sound"] * (got < 3 * 48000 or loud < 0.05)


if __name__ == "__main__":
    WORK.mkdir(parents=True, exist_ok=True)
    speech()
    asyncio.run(main())
