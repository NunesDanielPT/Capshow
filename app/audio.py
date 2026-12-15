"""Audio sources and playback. A source calls sink(stereo float32 at 48 kHz) from its own thread."""
import queue
import re
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

import numpy as np

from i18n import tr

SR = 16000
SCHEMES = {"srt", "rtmp", "rtmps", "http", "https", "rtsp", "udp", "rtp"}
FORMAT = "bestaudio[ext=webm]/bestaudio/best"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def com():
    """Windows sound needs COM on every thread that opens a card."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.ole32.CoInitializeEx(None, 0)


def _cards(kind):
    import sounddevice as sd
    apis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        if d[f"max_{kind}_channels"] > 0:
            yield i, d, apis[d["hostapi"]]["name"]


def devices(refresh=False, kind="input"):
    """Input or output devices. On Windows only WASAPI names, so each card is listed once."""
    try:
        import sounddevice as sd
        com()
        if refresh:
            sd._terminate()
            sd._initialize()
        cards = list(_cards(kind))
        if any("WASAPI" in api for _, _, api in cards):
            cards = [c for c in cards if "WASAPI" in c[2]]
        return [dict(index=i, name=d["name"], channels=d[f"max_{kind}_channels"],
                     dante="dante" in d["name"].lower() or "dvs" in d["name"].lower()) for i, d, _ in cards]
    except Exception as e:
        print("audio devices:", repr(e), flush=True)
        return []


def ways(name, kind):
    """Every way Windows offers to open this card, best first. Some drivers refuse one and accept another."""
    import sounddevice as sd
    order = ("WASAPI", "DirectSound", "MME")
    cards = list(_cards(kind))
    if not name:
        index = sd.default.device[0 if kind == "input" else 1]
        name = sd.query_devices(index)["name"] if index >= 0 else ""
    found = []
    for i, d, api in cards:
        # MME cuts names at 31 characters.
        if d["name"] == name or (name and min(len(d["name"]), len(name)) >= 20 and (d["name"].startswith(name[:30]) or name.startswith(d["name"][:30]))):
            rank = next((k for k, o in enumerate(order) if o in api), None)
            if rank is not None or sys.platform != "win32":
                found.append((rank or 0, i, d, api))
    return [x[1:] for x in sorted(found, key=lambda x: x[0])]


def open_card(name, kind, make):
    """Open with the first way that really starts. Returns (stream, name, rate)."""
    com()
    options = ways(name, kind)
    if not options:
        raise RuntimeError(tr("não está ligada"))
    for index, d, api in options:
        top = d[f"max_{kind}_channels"]
        for chans in ([top] if kind == "input" else dict.fromkeys((min(2, top), top, 1))):
            rate = int(d["default_samplerate"])
            stream = None
            try:
                stream = make(index, chans, rate)
                stream.start()
                print(f"audio {kind}: {d['name']} via {api}, {chans} ch, {rate} Hz", flush=True)
                return stream, d["name"], rate
            except Exception as e:
                print(f"audio {kind}: {d['name']} via {api}, {chans} ch refused: {e!r}", flush=True)
                if stream:
                    stream.close()
    if kind == "input" and sys.platform == "win32":
        raise RuntimeError(tr("o Windows não a deixou abrir. Vê em Definições do Windows, Privacidade, Microfone, se as apps podem usá-lo"))
    raise RuntimeError(tr("o Windows não a deixou abrir"))


class Resample:
    """Sample-rate converter for packed stereo (n x 2) or mono (n) float32."""

    def __init__(self, rate_in, rate_out, channels_in=2, channels_out=2):
        import av
        self.av, self.rate, self.ci, self.co = av, rate_in, "mono" if channels_in == 1 else "stereo", channels_out
        self.res = av.AudioResampler(format="flt", layout="mono" if channels_out == 1 else "stereo", rate=rate_out)

    def __call__(self, x):
        f = self.av.AudioFrame.from_ndarray(np.ascontiguousarray(x, np.float32).reshape(1, -1), format="flt", layout=self.ci)
        f.sample_rate = self.rate
        out = [r.to_ndarray().reshape(-1) for r in self.res.resample(f)]
        out = np.concatenate(out) if out else np.zeros(0, np.float32)
        return out if self.co == 1 else out.reshape(-1, 2)


class Speaker:
    """Plays 48 kHz stereo blocks on a chosen output card."""
    AHEAD = 0.12  # seconds kept in hand, against small gaps

    def __init__(self, name, status):
        self.name, self.status = name, status
        self.queue, self.closed, self.lock = queue.Queue(500), threading.Event(), threading.Lock()
        self.buf, self.rate = np.zeros((0, 2), np.float32), 48000
        threading.Thread(target=self._run, daemon=True).start()

    def push(self, x):
        try:
            self.queue.put_nowait(x)
        except queue.Full:
            pass

    def close(self):
        self.closed.set()

    def _run(self):
        stream = None
        try:
            import sounddevice as sd
            playing = [False]

            def cb(out, frames, t, flags):
                out[:] = 0
                with self.lock:
                    if not playing[0] and len(self.buf) < self.AHEAD * self.rate:
                        return
                    part, self.buf = self.buf[:frames], self.buf[frames:]
                playing[0] = len(part) == frames
                if out.shape[1] == 1:
                    out[:len(part), 0] = part.mean(axis=1)
                else:
                    out[:len(part), :2] = part
            stream, name, self.rate = open_card(self.name, "output", lambda i, c, r: sd.OutputStream(
                device=i, channels=c, samplerate=r, dtype="float32", callback=cb))
            res = Resample(48000, self.rate)
            self.status(True, name)
            while not self.closed.is_set():
                try:
                    x = self.queue.get(timeout=0.3)
                except queue.Empty:
                    x = None
                if not stream.active:
                    raise RuntimeError(tr("foi desligada"))
                if x is None:
                    continue
                new = res(x)
                with self.lock:
                    self.buf = np.concatenate([self.buf, new])
                    # Never drift behind the room: keep only the newest sound.
                    if len(self.buf) > 0.5 * self.rate:
                        self.buf = self.buf[-int(self.AHEAD * 1.5 * self.rate):]
        except Exception as e:
            print("speaker:", repr(e), flush=True)
            why = str(e) if isinstance(e, RuntimeError) else tr("o Windows não a deixou abrir")
            self.status(False, tr("Não consigo tocar o som na placa “{name}”: {why}.", name=self.name or "Windows", why=why))
        finally:
            if stream:
                stream.close()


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
        import sounddevice as sd
        while not self.closed.is_set():
            stream = None
            try:
                q, last = queue.Queue(200), [time.monotonic()]
                lost, told = [0], 0  # blocks Windows dropped before we got them

                def cb(data, frames, t, flags):
                    last[0] = time.monotonic()
                    lost[0] += bool(flags.input_overflow)
                    pick = [c for c in self.channels if c < data.shape[1]] or [0]
                    try:
                        q.put_nowait(data[:, pick].copy())
                    except queue.Full:
                        pass
                stream, _, rate = open_card(self.name, "input", lambda i, c, r: sd.InputStream(
                    device=i, channels=c, samplerate=r, dtype="float32", blocksize=r // 20, callback=cb))
                res = Resample(rate, 48000)
                self.status(True, "")
                while not self.closed.is_set():
                    try:
                        a = q.get(timeout=0.5)
                    except queue.Empty:
                        if time.monotonic() - last[0] > 3:
                            raise RuntimeError(tr("deixou de enviar áudio"))
                        continue
                    if lost[0] >= max(1, told * 2):
                        told = lost[0]
                        print("audio input lost sound,", told, "times", flush=True)
                    # Two channels stay left and right. Any other number is mixed to both sides.
                    self.sink(res(a if a.shape[1] == 2 else np.repeat(a.mean(axis=1, keepdims=True), 2, axis=1)))
            except Exception as e:
                print("device:", repr(e), flush=True)
                why = str(e) if isinstance(e, RuntimeError) else tr("o Windows não a deixou abrir")
                self.status(False, tr("Placa “{name}”: {why}. A tentar de novo.", name=self.name, why=why))
                self.closed.wait(2)
            finally:
                if stream:
                    stream.close()


def resolve(url):
    """(address, headers, piped). Piped = yt-dlp has to fetch the sound itself."""
    parts = urlsplit(url)
    if parts.scheme not in SCHEMES or not parts.netloc:
        raise ValueError(tr("Endereço inválido. Usa srt://, rtmp://, rtsp://, udp:// ou https://"))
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
            raise PageError(tr("Este site está a pedir login para este vídeo."))
        if any(x in text for x in ("private", "unavailable", "removed", "not available")):
            raise PageError(tr("Este vídeo não está disponível."))
        if "live event will begin" in text or "premieres in" in text:
            raise PageError(tr("Este direto ainda não começou."))
        raise PageError(tr("Não consegui abrir esta página."))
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
                cmd += ["-i", "pipe:0" if piped else url, "-vn", "-ac", "2", "-ar", "48000", "-f", "f32le", "pipe:1"]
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
                    raw = self.proc.stdout.read(48000 // 20 * 8)
                    beat[0] = time.monotonic()
                    if len(raw) < 8:
                        break
                    if not got:
                        got, t0 = True, time.monotonic()
                        self.status(True, "")
                    a = np.frombuffer(raw[:len(raw) // 8 * 8], np.float32).reshape(-1, 2)
                    self.sink(a)
                    sent += len(a)
                    # Recordings arrive faster than real time: hold them to the clock.
                    ahead = sent / 48000 - (time.monotonic() - t0)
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
                    self.status(False, tr("A gravação chegou ao fim."))
                    return
                reason = tr("A stream terminou ou caiu.") if got else tr("Não consegui abrir a stream.")
                print("ffmpeg:", [x[:200] for x in errors], flush=True)
            except ValueError as e:
                self.status(False, str(e))
                return
            except PageError as e:
                reason = str(e)
            except Exception as e:
                print("stream:", repr(e), flush=True)
                reason = tr("Não consegui abrir a stream.")
            if not self.closed.is_set():
                self.status(False, reason + " " + tr("A tentar de novo."))
                self.closed.wait(3)
