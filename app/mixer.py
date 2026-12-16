"""The sound desk: two channels (input, translator), a master, and a bus for every destination.

Everything runs at 48 kHz stereo on its own clock. Cards that run slightly faster or slower
are evened out by the small buffer each Speaker keeps.
"""
import threading
import time

import numpy as np

RATE, BLOCK = 48000, 960  # 20 ms
OFF = -60  # a fader at the bottom is silence
OUTS = ("card", "ndi", "hdmi", "deck", "web", "room")
SOURCES = ("master", "input", "voice")


def gain(db, mute=False):
    return 0.0 if mute or db <= OFF else 10 ** (db / 20)


class Ring:
    """Stereo queue between a sound source and the desk clock."""

    def __init__(self, ahead, longest=None):
        self.ahead, self.longest = int(ahead * RATE), longest and int(longest * RATE)
        self.parts, self.size, self.playing, self.lock = [], 0, False, threading.Lock()

    def push(self, a):
        with self.lock:
            self.parts.append(a)
            self.size += len(a)
            # Live sound never falls behind: keep only the newest.
            if self.longest and self.size > self.longest:
                flat = np.concatenate(self.parts)[-self.ahead * 2:]
                self.parts, self.size = [flat], len(flat)

    def clear(self):
        with self.lock:
            self.parts, self.size, self.playing = [], 0, False

    def pull(self, n, finishing=False):
        out = np.zeros((n, 2), np.float32)
        with self.lock:
            if not self.playing and (self.size < self.ahead and not (finishing and self.size)):
                return out
            got = 0
            while got < n and self.parts:
                p = self.parts[0]
                k = min(n - got, len(p))
                out[got:got + k] = p[:k]
                got += k
                if k == len(p):
                    self.parts.pop(0)
                else:
                    self.parts[0] = p[k:]
            self.size -= got
            self.playing = got == n
        return out


def soft(a):
    """Rounds off peaks above -2 dB instead of cutting them."""
    top = 0.8
    big = np.abs(a) > top
    if big.any():
        a = a.copy()
        a[big] = np.sign(a[big]) * (top + (1 - top) * np.tanh((np.abs(a[big]) - top) / (1 - top)))
    return a


class Mixer(threading.Thread):
    def __init__(self, settings):
        super().__init__(daemon=True)
        self.set = settings  # live view of the saved desk, read on every block
        self.input, self.voice = Ring(0.08, 0.6), Ring(0.1)
        self.voice_done = True  # no more speech coming: play what is left
        self.sinks = {}  # destination -> function(stereo block)
        self.ear = None
        self.lock = threading.Lock()
        self.peaks = {}
        self.duck, self.last = 1.0, {}

    def route(self, name, sink):
        with self.lock:
            self.sinks = {k: v for k, v in self.sinks.items() if k != name}
            if sink:
                self.sinks[name] = sink

    def levels(self):
        with self.lock:
            p, self.peaks = self.peaks, {}
        return p

    def _smooth(self, name, target):
        """Gain ramp over the block, so moving a fader never clicks."""
        was = self.last.get(name, target)
        self.last[name] = target
        return target if was == target else np.linspace(was, target, BLOCK, dtype=np.float32)[:, None]

    def step(self):
        m = self.set.machine["mix"]
        a = self.input.pull(BLOCK)
        t = self.voice.pull(BLOCK, self.voice_done)
        speaking = self.voice.playing
        # Interpreter style: the original goes down while the translation is read.
        want = gain(m["duckDb"]) if m["duck"] and speaking else 1.0
        self.duck += (want - self.duck) * (0.25 if want < self.duck else 0.04)
        seen = {"input": a, "voice": t}
        ch = {"input": a * self._smooth("input", gain(m["input"]["db"], m["input"]["mute"]) * self.duck),
              "voice": t * self._smooth("voice", gain(m["voice"]["db"], m["voice"]["mute"]))}
        ch["master"] = soft((ch["input"] + ch["voice"]) * self._smooth("master", gain(m["master"]["db"], m["master"]["mute"])))
        seen["master"] = ch["master"]
        with self.lock:
            sinks = list(self.sinks.items())
        for name, sink in sinks:
            o = m[name]
            if o["src"] == "both":
                # Two sounds side by side: what was said, never lowered for the translator, and the translator.
                k = self._smooth("out-" + name, gain(o["db"]))
                pair = [soft(seen[s] * (not m[s]["mute"]) * k) for s in ("input", "voice")]
                seen[name] = soft(pair[0] + pair[1])
                sink(pair)
            elif o["src"] in ch:
                # A single channel on its own goes out at full level: this output's fader sets it.
                base = ch["master"] if o["src"] == "master" else seen[o["src"]] * (not m[o["src"]]["mute"])
                block = soft(base * self._smooth("out-" + name, gain(o["db"])))
                seen[name] = block
                sink(block)
        ear = self.ear
        if ear:
            s = self.set.machine["listen"]
            # Solo for the operator only, before faders and mutes. Nothing here reaches an output.
            ear.push(soft(seen[s["src"]] * self._smooth("ear", (s["volume"] / 100) ** 2)))
        with self.lock:
            for k, v in seen.items():
                new = np.abs(v).max(axis=0)
                self.peaks[k] = np.maximum(self.peaks.get(k, 0), new)

    def run(self):
        nxt = time.perf_counter()
        while True:
            nxt += BLOCK / RATE
            wait = nxt - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            elif wait < -0.5:
                nxt = time.perf_counter()  # the computer slept
            try:
                self.step()
            except Exception as e:
                print("mixer:", repr(e), flush=True)
                time.sleep(0.2)
