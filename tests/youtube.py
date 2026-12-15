"""Tries a real YouTube recording: python tests/youtube.py APP_DIR URL. Needs an address YouTube does not block."""
import sys
import time

sys.path.insert(0, sys.argv[1] + "/app")
import audio  # noqa: E402

got, t0 = [0], time.time()
s = audio.Stream(sys.argv[2], lambda a, lv: got.__setitem__(0, got[0] + len(a)), lambda ok, msg: print(round(time.time() - t0, 1), ok, msg, flush=True))
time.sleep(40)
s.close()
print("seconds of sound:", got[0] / audio.SR)
sys.exit(got[0] < 15 * audio.SR)
