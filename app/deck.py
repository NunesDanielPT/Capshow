"""Blackmagic output: finds the cards and keeps capdeck.exe fed with captions and sound."""
import json
import os
import queue
import struct
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
# The tests point this to a build with pretend cards.
HELPER = os.environ.get("CAPSHOW_DECK", "").split("|") if os.environ.get("CAPSHOW_DECK") else [str(ROOT / "capdeck.exe")]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MODES = {"Hi50": ("1080i50", 1920), "Hp50": ("1080p50", 1920), "Hp25": ("1080p25", 1920), "Hi59": ("1080i59.94", 1920), "Hp59": ("1080p59.94", 1920),
         "Hp60": ("1080p60", 1920), "Hp29": ("1080p29.97", 1920), "Hp30": ("1080p30", 1920), "hp50": ("720p50", 1280), "hp59": ("720p59.94", 1280),
         "hp60": ("720p60", 1280), "4k25": ("2160p25", 3840), "4k29": ("2160p29.97", 3840), "4k30": ("2160p30", 3840), "4k50": ("2160p50", 3840),
         "4k59": ("2160p59.94", 3840), "4k60": ("2160p60", 3840)}


def cards():
    """dict(driver=bool, cards=[...]). Asks Windows every time: cards on USB and Thunderbolt come and go."""
    try:
        r = subprocess.run(HELPER + ["list"], capture_output=True, timeout=20, creationflags=NO_WINDOW)
        return json.loads(r.stdout.decode("utf-8").strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        print("deck list:", repr(e), flush=True)
        return dict(driver=False, cards=[])


def picture(drawn, width):
    """The drawn captions as the helper wants them, at the size of the output."""
    if not drawn:
        return struct.pack("<ii", 0, 0)
    im, top = drawn[0].convert("RGBA"), drawn[1]
    k = width / im.width
    if k != 1:
        # Resized with the colour weighed by its alpha, or edges would get dark.
        y0 = round(top * k)
        im = im.convert("RGBa").resize((width, max(1, round(im.height * k))), Image.LANCZOS).convert("RGBA")
        top = y0
    cut = max(0, -top)
    tall = min(im.height, width * 9 // 16 - top)
    if tall <= cut:
        return struct.pack("<ii", 0, 0)
    if cut or tall < im.height:
        im, top = im.crop((0, cut, width, tall)), top + cut
    return struct.pack("<ii", top, im.height) + im.tobytes()


class Deck:
    """One running output. `status(event)` gets what the helper says, and {"event": "end"} when it is gone."""

    def __init__(self, opts, status):
        self.opts, self.status = opts, status
        self.width = MODES[opts["mode"]][1]
        self.new, self.sounds = None, queue.Queue(50)  # only the newest picture matters
        self.go, self.closing = threading.Event(), False
        args = ["play"] + [x for k, v in opts.items() if v not in ("", None) for x in ("--" + k, str(v))]
        self.proc = subprocess.Popen(HELPER + args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=NO_WINDOW)
        threading.Thread(target=self.read, daemon=True).start()
        threading.Thread(target=self.write, daemon=True).start()

    def show(self, drawn):
        self.new = (drawn,)
        self.go.set()

    def sound(self, block):
        try:
            self.sounds.put_nowait(np.asarray(block, np.float32).tobytes())
            self.go.set()
        except queue.Full:
            pass  # the card is gone or stuck: never hold the desk

    def send(self, kind, data):
        self.proc.stdin.write(kind + struct.pack("<I", len(data)) + data)

    def write(self):
        try:
            while not self.closing:
                self.go.wait()
                self.go.clear()
                new, self.new = self.new, None
                if new:
                    self.send(b"P", picture(new[0], self.width))
                while not self.sounds.empty():
                    self.send(b"A", self.sounds.get())
                self.proc.stdin.flush()
        except (OSError, ValueError):
            pass  # it ended; read() tells
        try:
            self.proc.stdin.close()
        except OSError:
            pass

    def read(self):
        for line in self.proc.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            self.status(self, m)
        self.proc.wait()
        self.status(self, dict(event="end"))

    def close(self, wait=3):
        """Black on the way out is the card's own choice; we only let go of it."""
        self.closing = True
        self.go.set()
        try:
            self.proc.wait(wait)
        except subprocess.TimeoutExpired:
            self.proc.kill()
