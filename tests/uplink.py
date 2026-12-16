"""Sends to the test platform and breaks the connection on the way. python tests/uplink.py APP_DIR"""
import asyncio
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from platform_in import KEY, Platform  # noqa: E402

import uplink  # noqa: E402

bad, PORT = [], 18931


def check_(what, ok, *seen):
    print("ok  " if ok else "BAD ", what, *seen, flush=True)
    if not ok:
        bad.append(what)


async def until(fn, s=15):
    t = time.time()
    while time.time() - t < s:
        if fn():
            return True
        await asyncio.sleep(0.05)
    return False


async def main():
    for u, ok in (("https://x.pt/api/s/", True), ("http://x.pt/s", False), ("http://192.168.1.5:80/s", True), ("ola", False)):
        try:
            uplink.check(u)
            check_("address " + u, ok)
        except ValueError:
            check_("address " + u, not ok)
    p = Platform()
    await p.start(PORT)
    seen = []
    ups = []

    def up(room="sala-1", key=KEY):
        x = uplink.Uplink(f"http://127.0.0.1:{PORT}/api/{room}", key, "0", lambda who, i: seen.append(i))
        ups.append(x)
        return x
    for args, word in ((dict(key="errada"), "chave"), (dict(room="outra"), "não encontra")):
        seen.clear()
        x = up(**args)
        x.start()
        check_("refused: " + word, await until(lambda: any(word in i["msg"] for i in seen)), seen[-1:])
        x.close()
        x.join(5)
    seen.clear()
    u = up()
    u.start()
    check_("connected", await until(lambda: seen and seen[-1]["state"] == "ligada" and seen[-1]["people"] == 12), seen[-1:])
    u.begin(dict(id="s1", event="E", lang="pt", target="en"))
    u.set_sound("both")
    stop = threading.Event()

    def desk():
        t0, i = time.perf_counter(), 0
        while not stop.is_set():
            t = (np.arange(960) + i * 960) / 48000
            u.sound([np.repeat((0.5 * np.sin(2 * np.pi * f * t))[:, None], 2, 1).astype(np.float32) for f in (300, 900)])
            i += 1
            time.sleep(max(0, t0 + i * 0.02 - time.perf_counter()))
    threading.Thread(target=desk, daemon=True).start()
    check_("sound connected", await until(lambda: seen[-1]["sound"] == "ligado"), seen[-1:])
    row = lambda n, **k: dict(t="phrase", session="s1", id=n, at="", lang="pt", text=f"Frase {n}", **k)
    for n in range(1, 6):
        u.phrase(row(n))
        u.phrase(row(n, tr=f"Phrase {n}", to="en"))
        await asyncio.sleep(0.1)
    u.clear()
    u.show(False)
    check_("phrases", await until(lambda: len(p.phrases) == 5 and all(x.get("tr") for x in p.phrases.values())))
    check_("clear and hide", await until(lambda: {"t": "clear"} in p.got and {"t": "show", "on": False} in p.got))
    p.sound.clear()
    p.floor.clear()
    await asyncio.sleep(5)
    s, peak, lost = p.heard()
    check_("5 s of sound", 4.7 < s < 5.3 and 0.4 < peak < 0.6 and lost == 0, round(s, 2), round(peak, 2), lost)

    s, peak, lost = p.heard(p.floor)
    check_("5 s of floor", 4.7 < s < 5.3 and 0.4 < peak < 0.6 and lost == 0, round(s, 2), round(peak, 2), lost)

    def pitch(sound):
        a = np.concatenate([x for _, _, x in sound][-100:]).astype(float)
        return round(float(np.fft.rfftfreq(len(a), 1 / 48000)[np.abs(np.fft.rfft(a)).argmax()]))
    check_("floor and translation each in their place", abs(pitch(p.floor) - 300) < 5 and abs(pitch(p.sound) - 900) < 5, pitch(p.floor), pitch(p.sound))

    # The internet goes away while people speak.
    await p.ws.close()
    for pc in p.pcs.values():
        await pc.close()
    await p.runner.cleanup()
    check_("notices", await until(lambda: seen[-1]["state"] == "erro"), seen[-1:])
    for n in range(6, 9):
        u.phrase(row(n, tr=f"Phrase {n}", to="en"))
    q = Platform()
    q.split = False  # comes back as an older platform, with a single sound
    await asyncio.sleep(1)
    await q.start(PORT)
    check_("comes back by itself, with what was missed", await until(lambda: len(q.phrases) == 8 and q.sessions, 25), len(q.phrases))
    check_("still hidden", await until(lambda: {"t": "show", "on": False} in q.got))
    check_("sound comes back", await until(lambda: q.heard()[0] > 1, 25), q.heard())
    check_("older platform gets only the translation", not q.floor and abs(pitch(q.sound) - 900) < 5 and "floor" in seen[-1]["why"], seen[-1:])
    u.set_sound(False)
    check_("sound off ends the session", await until(lambda: q.deleted >= 1 and seen[-1]["sound"] == ""), q.deleted)
    u.end()
    check_("end", await until(lambda: q.sessions[-1]["live"] is False))
    # A platform that takes the sound on the same connection.
    await q.ws.close()
    await q.runner.cleanup()
    w = Platform()
    w.inline = True
    await w.start(PORT)
    u.begin(dict(id="s2", event="E", lang="pt", target="en"))
    u.set_sound("both")
    check_("same connection", await until(lambda: w.heard(w.floor)[0] > 0.3, 25), seen[-1:])
    w.sound.clear()
    w.floor.clear()
    await asyncio.sleep(5)
    for what, s in (("floor", w.floor), ("translation", w.sound)):
        check_("5 s of " + what + " on the same connection", 4.7 < w.heard(s)[0] < 5.3 and 0.4 < w.heard(s)[1] < 0.6, w.heard(s)[:2])
    check_("each in their place", abs(pitch(w.floor) - 300) < 5 and abs(pitch(w.sound) - 900) < 5 and not w.pcs, pitch(w.floor), pitch(w.sound))
    u.set_sound("both", voice=False)
    await asyncio.sleep(0.5)
    n, f = len(w.sound), len(w.floor)
    await asyncio.sleep(1)
    check_("no voice, no translation sent, floor goes on", len(w.sound) == n and len(w.floor) > f)
    stop.set()
    u.close()
    u.join(6)
    check_("closes", not u.is_alive())
    print("problems:", bad)

asyncio.run(main())
sys.exit(bool(bad))
