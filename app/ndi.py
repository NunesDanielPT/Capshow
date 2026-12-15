"""NDI output with transparency at a steady 25 fps, and the sound the desk sends to it."""
import threading
from fractions import Fraction

import numpy as np

from i18n import tr


class Ndi(threading.Thread):
    def __init__(self, name, status):
        super().__init__(daemon=True)
        self.source, self.status, self.stop = name, status, threading.Event()
        self.data = np.zeros(1920 * 1080 * 4, np.uint8)
        self.sender, self.parts = None, []

    def show(self, image):
        r, g, b, a = image.split()
        # NDI wants BGRA with straight (not premultiplied) alpha.
        self.data = np.dstack([np.asarray(c) for c in (b, g, r, a)]).reshape(-1).copy()

    def sound(self, block):
        s = self.sender
        if not s:
            self.parts = []
            return
        self.parts.append(block)
        # Short blocks arrive broken at the other end. A tenth of a second at a time is solid.
        if len(self.parts) == 5:
            s.write_audio(np.ascontiguousarray(np.concatenate(self.parts).T, np.float32))
            self.parts = []

    def run(self):
        try:
            from cyndilib.audio_frame import AudioSendFrame
            from cyndilib.sender import Sender
            from cyndilib.video_frame import VideoSendFrame
            from cyndilib.wrapper.ndi_structs import FourCC
            vf = VideoSendFrame()
            vf.set_resolution(1920, 1080)
            vf.set_frame_rate(Fraction(25, 1))
            vf.set_fourcc(FourCC.BGRA)
            s = Sender(self.source, clock_video=True, clock_audio=False)
            s.set_video_frame(vf)
            af = AudioSendFrame()
            af.sample_rate, af.num_channels = 48000, 2
            af.set_max_num_samples(4800)
            s.set_audio_frame(af)
            with s:
                self.sender = s
                self.status(True, "")
                while not self.stop.is_set():
                    s.write_video(self.data)
                self.sender = None
        except Exception as e:
            print("ndi:", repr(e), flush=True)
            self.status(False, tr("Não consegui iniciar o NDI."))
