"""Audio sources. Each one calls sink(mono float32 at 16 kHz) from its own thread."""
import os
import queue
import re
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

import numpy as np

SR = 16000
SCHEMES = {"srt", "rtmp", "rtmps", "http", "https", "rtsp", "udp", "rtp"}
FORMAT = "bestaudio[ext=webm]/bestaudio/best"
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
    """(address, headers, piped). Piped = yt-dlp has to fetch the sound itself."""
    parts = urlsplit(url)
    if parts.scheme not in SCHEMES or not parts.netloc:
        raise ValueError("Endereço inválido. Usa srt://, rtmp://, rtsp://, udp:// ou https://")
    media = (".m3u8", ".mp3", ".aac", ".ts", ".mp4", ".wav", ".ogg", ".opus", ".flac", ".mpd", ".m4a")
    if parts.scheme not in ("http", "https") or parts.path.lower().endswith(media):
        return url, {}, False
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL({"format": FORMAT, "quiet": True, "noplaylist": True, "socket_timeout": 10}) as y:
            info = y.extract_info(url, download=False)
    except Exception as e:
        print("yt-dlp:", str(e)[:400], flush=True)
        text = str(e).lower()
        if "unsupported url" in text:
            return url, {}, False  # plain audio servers (Icecast) have no extension
        if "sign in" in text or "log in" in text or "login" in text:
            raise PageError("Este site está a pedir login para este vídeo.")
        if any(x in text for x in ("private", "unavailable", "removed", "not available")):
            raise PageError("Este vídeo não está disponível.")
        if "live event will begin" in text or "premieres in" in text:
            raise PageError("Este direto ainda não começou.")
        raise PageError("Não consegui abrir esta página.")
    if info.get("is_live") or "m3u8" in (info.get("protocol") or ""):
        return info["url"], info.get("http_headers") or {}, False
    # YouTube refuses recordings (403) unless they are asked for in small ranges, which yt-dlp does.
    return url, {}, True


class PageError(Exception):
    pass


class Stream(Source):
    """Network stream. Only audio is decoded (-vn), and it reconnects by itself."""

    def __init__(self, url, sink, status):
        self.url, self.proc, self.page = url.strip(), None, None
        super().__init__(sink, status)

    def close(self):
        super().close()
        self.kill()

    def kill(self):
        for p in (self.proc, self.page):
            if p and p.poll() is None:
                p.kill()

    def fetch_page(self, url, exe):
        """yt-dlp writing the sound to a pipe. It waits by itself when we are ahead."""
        python = re.sub(r"pythonw(\.exe)$", r"python\1", sys.executable, flags=re.I)
        return subprocess.Popen([python, "-m", "yt_dlp", "--quiet", "--no-warnings", "--no-playlist", "--no-part", "--no-cache-dir",
                                 "--ffmpeg-location", exe, "-f", FORMAT, "-o", "-", "--", url],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, creationflags=NO_WINDOW)

    def _run(self):
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        while not self.closed.is_set():
            got = False
            try:
                self.page = None
                url, headers, piped = resolve(self.url)
                cmd = [exe, "-hide_banner", "-loglevel", "info", "-nostats", "-nostdin"]
                if url.startswith("http") and headers:
                    cmd += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
                cmd += ["-i", "pipe:0" if piped else url, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1"]
                if self.closed.is_set():
                    return
                if piped:
                    self.page = self.fetch_page(url, exe)
                self.proc = subprocess.Popen(cmd, stdin=self.page.stdout if piped else subprocess.DEVNULL,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
                if piped:
                    self.page.stdout.close()  # ffmpeg owns the reading end now
                errors, beat, recorded = [], [time.monotonic()], [piped]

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
                        # A page needs longer for its first sound.
                        if time.monotonic() - beat[0] > (40 if piped and not got else 15) or self.closed.is_set():
                            self.kill()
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
                    done = False
                if piped and done:
                    try:
                        done = self.page.wait(5) == 0
                    except subprocess.TimeoutExpired:
                        done = False
                self.kill()
                if got and done and recorded[0] and not self.closed.is_set():
                    self.status(False, "A gravação chegou ao fim.")
                    return
                reason = "A stream terminou ou caiu." if got else "Não consegui abrir a stream."
                print("ffmpeg:", [x[:200] for x in errors], flush=True)
            except ValueError as e:
                self.status(False, str(e))
                return
            except PageError as e:
                reason = str(e)
            except Exception as e:
                print("stream:", repr(e), flush=True)
                reason = "Não consegui abrir a stream."
            if not self.closed.is_set():
                self.status(False, reason + " A tentar de novo.")
                self.closed.wait(3)
