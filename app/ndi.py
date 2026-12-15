"""NDI output with transparency, at a steady 25 fps."""
import threading
from fractions import Fraction

import numpy as np

from i18n import tr


class Ndi(threading.Thread):
    def __init__(self, name, status):
        super().__init__(daemon=True)
        self.source, self.status, self.stop = name, status, threading.Event()
        self.data = np.zeros(1920 * 1080 * 4, np.uint8)

    def show(self, image):
        r, g, b, a = image.split()
        # NDI wants BGRA with straight (not premultiplied) alpha.
        self.data = np.dstack([np.asarray(c) for c in (b, g, r, a)]).reshape(-1).copy()

    def run(self):
        try:
            from cyndilib.sender import Sender
            from cyndilib.video_frame import VideoSendFrame
            from cyndilib.wrapper.ndi_structs import FourCC
            vf = VideoSendFrame()
            vf.set_resolution(1920, 1080)
            vf.set_frame_rate(Fraction(25, 1))
            vf.set_fourcc(FourCC.BGRA)
            s = Sender(self.source, clock_video=True)
            s.set_video_frame(vf)
            with s:
                self.status(True, "")
                while not self.stop.is_set():
                    s.write_video(self.data)
        except Exception as e:
            print("ndi:", repr(e), flush=True)
            self.status(False, tr("Não consegui iniciar o NDI."))
