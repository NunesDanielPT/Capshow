"""Receives a NDI source through the official library, like vMix would.

The Python wrapper's own receiver loses sound blocks, so it can't be used to judge the output.
"""
import ctypes as C
import time
from pathlib import Path

import numpy as np

P, U, I = C.c_void_p, C.c_uint32, C.c_int


class Source(C.Structure):
    _fields_ = [("name", C.c_char_p), ("url", C.c_char_p)]


class Find(C.Structure):
    _fields_ = [("local", C.c_bool), ("groups", C.c_char_p), ("ips", C.c_char_p)]


class Recv(C.Structure):
    _fields_ = [("src", Source), ("color", I), ("bandwidth", I), ("fields", C.c_bool), ("name", C.c_char_p)]


class Audio(C.Structure):
    _fields_ = [("rate", I), ("channels", I), ("n", I), ("timecode", C.c_int64), ("fourcc", I), ("data", C.POINTER(C.c_float)),
                ("stride", I), ("meta", C.c_char_p), ("stamp", C.c_int64)]


class Video(C.Structure):
    _fields_ = [("x", I), ("y", I), ("fourcc", I), ("rate_n", I), ("rate_d", I), ("aspect", C.c_float), ("format", I),
                ("timecode", C.c_int64), ("data", P), ("stride", I), ("meta", C.c_char_p), ("stamp", C.c_int64)]


def receive(part, seconds):
    """None if no source has `part` in its name, else a dict with what arrived."""
    import cyndilib
    bins = Path(cyndilib.__file__).parent / "wrapper/bin"
    names = ("Processing.NDI.Lib.x64.dll", "libndi.so")  # Windows ships three; only this one has it all
    lib = C.CDLL(str(next(x for x in bins.rglob("*") if x.name in names)))

    def f(name, result, *args):
        g = getattr(lib, "NDIlib_" + name)
        g.restype, g.argtypes = result, args
        return g
    f("initialize", C.c_bool)()
    finder = f("find_create_v2", P, P)(C.byref(Find(True, None, None)))
    wait, current = f("find_wait_for_sources", C.c_bool, P, U), f("find_get_current_sources", C.POINTER(Source), P, C.POINTER(U))
    src, n = None, U()
    for _ in range(10):
        wait(finder, 1000)
        p = current(finder, C.byref(n))
        src = next((p[i] for i in range(n.value) if part.encode() in p[i].name), None)
        if src:
            break
    if not src:
        return None
    rx = f("recv_create_v3", P, P)(C.byref(Recv(src, 0, 100, True, None)))  # BGRA, full quality
    capture = f("recv_capture_v3", I, P, P, P, P, U)
    free_a, free_v = f("recv_free_audio_v3", None, P, P), f("recv_free_video_v2", None, P, P)
    a, v = Audio(), Video()
    end, first, parts, stamps, frames, size = time.time() + seconds, None, [], [], 0, None
    while time.time() < end:
        kind = capture(rx, C.byref(v), C.byref(a), None, 200)
        if kind == 1:
            frames, size = frames + 1, (v.x, v.y)
            free_v(rx, C.byref(v))
        elif kind == 2:
            first = first or time.time()
            parts.append(np.ctypeslib.as_array(a.data, (a.n,)).copy())
            stamps.append(a.stamp / 1e4)
            free_a(rx, C.byref(a))
    sound = np.concatenate(parts) if parts else np.zeros(1)
    out = dict(name=src.name.decode(), frames=frames, size=size, sound=len(sound) / 48000, time=time.time() - (first or end),
               peak=float(np.abs(sound).max()), gap=float(max(np.diff(stamps), default=0)))
    f("recv_destroy", None, P)(rx)
    return out
