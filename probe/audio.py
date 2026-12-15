import ctypes, sys, threading, time, traceback
import numpy as np, sounddevice as sd
print([a["name"] for a in sd.query_hostapis()])
for i, d in enumerate(sd.query_devices()): print(i, d["name"], d["hostapi"], d["max_input_channels"], d["max_output_channels"], d["default_samplerate"])
def play(i, com, extra):
    d = sd.query_devices(i)
    if com is not None: print("  CoInitializeEx", ctypes.windll.ole32.CoInitializeEx(None, com))
    def cb(o, n, t, f): o[:] = 0
    try:
        with sd.OutputStream(device=i, channels=min(2, d["max_output_channels"]), samplerate=d["default_samplerate"], dtype="float32", callback=cb, extra_settings=extra): time.sleep(.5)
        print("  ok")
    except Exception as e: print("  FAIL", repr(e))
for i, d in enumerate(sd.query_devices()):
    if d["max_output_channels"]:
        for com in (None, 0, 2):
            print(i, sd.query_hostapis(d["hostapi"])["name"], d["name"], "com", com)
            t = threading.Thread(target=play, args=(i, com, None)); t.start(); t.join()
