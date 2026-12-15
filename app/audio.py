"""Audio sources. Each one calls sink(mono float32 at 16 kHz) from its own thread."""
import os
import queue
import re
import subprocess
import threading
import time
from urllib.parse import urlsplit

import numpy as np

SR = 16000
SCHEMES = {"srt", "rtmp", "rtmps", "http", "https", "rtsp", "udp", "rtp"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def devices(refresh=False):
    """Input devices. On Windows only WASAPI, so each card is listed once."""
    try:
        import sounddevice as sd
        if refresh:
            sd._terminate()
            sd._initialize()
        apis = sd.query_hostapis()
        wanted = [i for i, a in enumerate(apis) if "WASAPI" in a["name"]] or range(len(apis))
        out = []
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and d["hostapi"] in wanted:
                low = d["name"].lower()
                out.append(dict(index=i, name=d["name"], channels=d["max_input_channels"],
                                dante="dante" in low or "dvs" in low))
        return out
    except Exception as e:
        print("audio devices:", repr(e), flush=True)
        return []


class Source:
    def __init__(self, sink, status):
        self.sink, self.status, self.closed = sink, status, threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        self.closed.set()


class Device(Source):
    """Sound card or Dante Virtual Soundcard. Reopens by itself if it disappears."""

    def __init__(self, name, channels, sink, status):
        self.name, self.channels = name, channels
        super().__init__(sink, status)

    def _run(self):
        import av
        import sounddevice as sd
        while not self.closed.is_set():
            try:
                found = next((d for d in devices() if d["name"] == self.name), None)
                if not found:
                    raise RuntimeError("não encontrada")
                info = sd.query_devices(found["index"])
                rate, pick = int(info["default_samplerate"]), [c for c in self.channels if c < found["channels"]] or [0]
                q, last = queue.Queue(200), [time.monotonic()]

                def cb(data, frames, t, flags):
                    last[0] = time.monotonic()
                    try:
                        q.put_nowait(data[:, pick].mean(axis=1))
                    except queue.Full:
                        pass
                res = av.AudioResampler(format="flt", layout="mono", rate=SR)
                with sd.InputStream(device=found["index"], channels=found["channels"], samplerate=rate,
                                    dtype="float32", blocksize=rate // 20, callback=cb):
                    self.status(True, "")
                    while not self.closed.is_set():
                        try:
                            a = q.get(timeout=0.5)
                        except queue.Empty:
                            if time.monotonic() - last[0] > 3:
                                raise RuntimeError("deixou de enviar áudio")
                            continue
                        f = av.AudioFrame.from_ndarray(a.reshape(1, -1).astype(np.float32), format="flt", layout="mono")
                        f.sample_rate = rate
                        for r in res.resample(f):
                            self.sink(r.to_ndarray().reshape(-1).astype(np.float32))
            except Exception as e:
                print("device:", repr(e), flush=True)
                self.status(False, f"Placa “{self.name}”: {e}. A tentar de novo.")
                self.closed.wait(2)


def resolve(url):
    """Media address behind a web page (YouTube and similar), or the address itself."""
    parts = urlsplit(url)
    if parts.scheme not in SCHEMES or not parts.netloc:
        raise ValueError("Endereço inválido. Usa srt://, rtmp://, rtsp://, udp:// ou https://")
    media = (".m3u8", ".mp3", ".aac", ".ts", ".mp4", ".wav", ".ogg", ".opus", ".flac", ".mpd", ".m4a")
    if parts.scheme not in ("http", "https") or parts.path.lower().endswith(media):
        return url, {}
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL({"format": "bestaudio/best", "quiet": True, "noplaylist": True, "socket_timeout": 10}) as y:
            info = y.extract_info(url, download=False)
        return info["url"], info.get("http_headers") or {}
    except Exception as e:
        print("yt-dlp:", repr(e), flush=True)
        return url, {}  # plain audio servers (Icecast) have no extension


class Stream(Source):
    """Network stream. Only audio is decoded (-vn), and it reconnects by itself."""

    def __init__(self, url, sink, status):
        self.url, self.proc = url.strip(), None
        super().__init__(sink, status)

    def close(self):
        super().close()
        if self.proc:
            self.proc.kill()

    def _run(self):
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        while not self.closed.is_set():
            got = False
            try:
                url, headers = resolve(self.url)
                cmd = [exe, "-hide_banner", "-loglevel", "info", "-nostats", "-nostdin"]
                if url.startswith("http") and headers:
                    cmd += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
                cmd += ["-i", url, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1"]
                if self.closed.is_set():
                    return
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
                errors, beat, recorded = [], [time.monotonic()], [False]

                def read_log(p=self.proc):
                    for raw in p.stderr:
                        text = raw.decode("utf-8", "replace").strip()
                        # Live sources have no known duration; recordings do.
                        if re.match(r"Duration: \d", text):
                            recorded[0] = True
                        errors.append(text)
                        del errors[:-4]
                threading.Thread(target=read_log, daemon=True).start()

                def watchdog(p=self.proc):
                    while p.poll() is None:
                        if time.monotonic() - beat[0] > 15 or self.closed.is_set():
                            p.kill()
                        time.sleep(0.5)
                threading.Thread(target=watchdog, daemon=True).start()
                t0, sent = None, 0
                while not self.closed.is_set():
                    raw = self.proc.stdout.read(SR // 20 * 4)
                    beat[0] = time.monotonic()
                    if len(raw) < 4:
                        break
                    if not got:
                        got, t0 = True, time.monotonic()
                        self.status(True, "")
                    a = np.frombuffer(raw[:len(raw) // 4 * 4], np.float32)
                    self.sink(a)
                    sent += len(a)
                    # Recordings arrive faster than real time: hold them to the clock.
                    ahead = sent / SR - (time.monotonic() - t0)
                    if ahead > 0.3:
                        self.closed.wait(ahead - 0.3)
                    elif ahead < -2:
                        t0, sent = time.monotonic(), 0
                try:
                    done = self.proc.wait(1) == 0
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    done = False
                if got and done and recorded[0] and not self.closed.is_set():
                    self.status(False, "A gravação chegou ao fim.")
                    return
                reason = "A stream terminou ou caiu." if got else "Não consegui abrir a stream."
                print("ffmpeg:", errors, flush=True)
            except ValueError as e:
                self.status(False, str(e))
                return
            except Exception as e:
                print("stream:", repr(e), flush=True)
                reason = "Não consegui abrir a stream."
            if not self.closed.is_set():
                self.status(False, reason + " A tentar de novo.")
                self.closed.wait(3)
