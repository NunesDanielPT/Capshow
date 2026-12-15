"""Checks what leaves each Blackmagic connector, with pretend cards (capdeck built with CAPDECK_FAKE).

CAPSHOW_DECK=path/to/capdeck-fake.exe python tests/deck.py APP_DIR DUMP_DIR
"""
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

APP, DUMP = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(APP))
DUMP.mkdir(parents=True, exist_ok=True)
os.environ["CAPDECK_DUMP"] = os.environ.get("CAPDECK_DUMP_AS") or str(DUMP)
import deck  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

bad = []


def check(what, ok, *seen):
    print("ok  " if ok else "BAD ", what, *seen, flush=True)
    if not ok:
        bad.append(what)


def captions():
    """White, half transparent red and nothing, in a strip 200 px from the bottom."""
    im = Image.new("RGBA", (1920, 100), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 639, 99), fill=(255, 255, 255, 255))
    d.rectangle((640, 0, 1279, 99), fill=(255, 0, 0, 128))
    return im, 880


def play(seconds=1.6, pictures=1, **opts):
    for f in DUMP.glob("1*"):
        f.unlink()
    events = []
    o = deck.Deck(opts, lambda _, m: events.append(m))
    for _ in range(100):
        if events:
            break
        time.sleep(0.1)
    t0, n = time.time(), 0
    for i in range(int(seconds * 50)):
        if i % max(1, int(seconds * 50) // (pictures + 1)) == 2 and n < pictures:
            o.show(captions() if n % 2 == 0 else None)
            n += 1
        t = (np.arange(960) + i * 960) / 48000
        o.sound(np.repeat((0.5 * np.sin(2 * np.pi * 443 * t))[:, None], 2, 1))
        time.sleep(max(0, t0 + i * 0.02 - time.time()))
    time.sleep(0.4)
    o.close(8)
    time.sleep(0.3)
    return events


def out(card, w=1920, h=1080, rgb=False):
    a = np.fromfile(DUMP / f"{card}.raw", np.uint8)
    return a.reshape(h, w, 4) if rgb else a.reshape(h, w, 2)


def note(card):
    return json.loads((DUMP / f"{card}.json").read_text())


def luma(a, y, x):
    return int(a[y, x, 1])


c = deck.cards()
check("four cards", c["driver"] and len(c["cards"]) == 4, [x["name"] for x in c["cards"]])
check("in and out", [(x["in"], x["out"]) for x in c["cards"]] == [(True, True), (True, True), (False, True), (True, False)])
check("own key and fill only on the Duo", [x["external"] for x in c["cards"]] == [True, False, False, False])
check("modes", "Hi50" in c["cards"][2]["modes"] and "4k50" not in c["cards"][2]["modes"] and not c["cards"][3]["modes"])

e = play(fill=1001, key=1002, mode="Hp50", audio=1, pictures=12, seconds=4)
check("fill + key on two outputs", e[0]["event"] == "ready" and e[0]["together"] and e[-1]["event"] == "end", e[0])
f, k = out(1001), out(1002)
check("fill: white, half red on black, black", luma(f, 900, 100) == 235 and abs(luma(f, 900, 900) - 39) <= 1 and luma(f, 900, 1500) == 16 and luma(f, 100, 100) == 16, luma(f, 900, 900))
check("key: full, half, none", luma(k, 900, 100) == 235 and abs(luma(k, 900, 900) - 126) <= 1 and luma(k, 900, 1500) == 16 and luma(k, 100, 100) == 16, luma(k, 900, 900))
check("key has no colour", bool((k[:, :, 0] == 128).all()))
check("caption in its place", luma(k, 879, 100) == 16 and luma(k, 880, 100) == 235 and luma(k, 979, 100) == 235 and luma(k, 980, 100) == 16)
a, b = note(1001), note(1002)
check("fill and key change in the same frame", a["changes"] == b["changes"] and len(a["changes"]) >= 10 and a["group"], a["changes"], b["changes"])
check("never without a picture", a["empty"] <= 1 and b["empty"] <= 1, a["empty"], b["empty"])
pcm = np.fromfile(DUMP / "1001.pcm", np.int32).reshape(-1, 2)[:, 0] / 2**31
on = np.flatnonzero(np.abs(pcm) > 0.01)
mid = pcm[on[0]:on[0] + 48000 * 3]
check("sound without breaks", a["gaps"] == 0 and np.abs(mid).max() > 0.45 and np.abs(np.diff(mid)).max() < 0.032, round(float(np.abs(np.diff(mid)).max()), 4), len(on) / 48000)
check("sound only on the fill", os.path.getsize(DUMP / "1002.pcm") == 0)

e = play(fill=1001, key=1003, mode="Hi50", pictures=5)
check("two different cards", e[0]["event"] == "ready" and not e[0]["together"] and not e[0]["sound"], e[0])
check("same picture on both", abs(len(note(1001)["changes"]) - len(note(1003)["changes"])) <= 1)

e = play(fill=1001, way="external", mode="Hp50")
f = out(1001, rgb=True)
check("the card's own key and fill", e[0]["event"] == "ready" and note(1001)["keyer"] == 1 and list(f[900, 900]) == [0, 0, 128, 128] and list(f[900, 100]) == [255] * 4 and not f[100].any(), f[900, 900])
e = play(fill=1001, way="internal", mode="Hp50")
check("over the incoming video", note(1001)["keyer"] == 2)

e = play(fill=1003, way="chroma", mode="hp50", color="00B140")
f = out(1003, 1280, 720)
green = [int(x) for x in (f[10, 10, 0], f[10, 10, 1], f[10, 11, 0])]
check("chroma in 720p", e[0]["h"] == 720 and green == [96, 129, 55] and luma(f, 600, 60) == 235, green)

check("no keyer, says so", play(fill=1003, way="external", mode="Hp50", seconds=0.1)[0].get("why") in ("keyer", "keymode"))
check("format the card lacks", play(fill=1003, way="chroma", mode="4k50", seconds=0.1)[0].get("why") == "mode")
check("card not there", play(fill=77, way="chroma", mode="Hp50", seconds=0.1)[0].get("why") == "gone")
check("input only", play(fill=1004, way="chroma", mode="Hp50", seconds=0.1)[0].get("why") == "output")
os.environ["CAPDECK_BUSY"] = "1002"
e = play(fill=1001, key=1002, mode="Hp50", seconds=0.1)
check("used by another program", e[0].get("why") == "busy" and "(2)" in e[0]["what"], e[0])
os.environ.pop("CAPDECK_BUSY")
os.environ["CAPDECK_NONE"] = "1"
check("no driver", deck.cards() == dict(driver=False, cards=[]) and play(fill=1001, way="chroma", mode="Hp50", seconds=0.1)[0].get("why") == "driver")
print("problems:", bad)
sys.exit(bool(bad))
