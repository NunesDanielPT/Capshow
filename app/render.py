"""Caption layout and drawing. One picture feeds every output, so they always match."""
import functools
import glob
import io
import os
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
HERE = Path(__file__).resolve().parent
OWN = "Atkinson Hyperlegible Next"
STYLE = dict(font=OWN, variant="SemiBold", size=64, color="#FFFFFF", color2="#FFD84A",
             outline=4, outlineColor="#000000",
             shadow=True, shadowColor="#000000", shadowX=0, shadowY=4, shadowBlur=8, shadowOpacity=70,
             box=False, boxColor="#000000", boxOpacity=70, boxPad=20,
             place="baixo", margin=70, align="centro", lines=2, width=80, spacing=118)


@functools.lru_cache(1)
def fonts():
    """{family: {variant: (file, index)}}"""
    out = {OWN: {"Regular": (str(HERE / "ui/fonts/ahn-400.ttf"), 0), "SemiBold": (str(HERE / "ui/fonts/ahn-600.ttf"), 0),
                 "ExtraBold": (str(HERE / "ui/fonts/ahn-800.ttf"), 0)}}
    if sys.platform == "win32":
        dirs = [os.path.join(os.environ["WINDIR"], "Fonts"),
                os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts")]
    else:
        dirs = ["/usr/share/fonts"]
    for d in dirs:
        for f in glob.glob(os.path.join(glob.escape(d), "**", "*.*"), recursive=True):
            ext = f.lower().rsplit(".", 1)[-1]
            if ext not in ("ttf", "otf", "ttc"):
                continue
            for i in range(12 if ext == "ttc" else 1):
                try:
                    family, variant = ImageFont.truetype(f, 20, index=i).getname()
                except (OSError, ValueError):
                    break
                if family and not family.startswith("."):
                    out.setdefault(family, {}).setdefault(variant or "Regular", (f, i))
    return out


CYRILLIC = re.compile("[\u0400-\u04ff]")


def font_for(s, text):
    """The bundled font has no Cyrillic: use a Windows one for those languages."""
    if s["font"] == OWN and CYRILLIC.search(text):
        other = next((f for f in ("Segoe UI", "Arial", "DejaVu Sans") if f in fonts()), OWN)
        return font(other, "Bold" if s["variant"] != "Regular" else "Regular", s["size"])
    return font(s["font"], s["variant"], s["size"])


@functools.lru_cache(32)
def font(family, variant, size):
    table = fonts().get(family) or fonts()[OWN]
    path, i = table.get(variant) or table.get("Regular") or next(iter(table.values()))
    return ImageFont.truetype(path, size, index=i)


def rgba(color, opacity=100):
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (round(255 * opacity / 100),)


def wrap(text, f, width):
    lines = [""]
    for word in text.split():
        trial = (lines[-1] + " " + word).strip()
        if lines[-1] and f.getlength(trial) > width:
            lines.append(word)
        else:
            lines[-1] = trial
    return lines


class Track:
    """Rolling caption: words are only added at the end, so lines never jump around."""

    def __init__(self):
        self.done, self.tail = "", ""

    def clear(self):
        self.done = self.tail = ""

    def set_tail(self, text):
        self.tail = text

    def commit(self, text):
        self.done, self.tail = (self.done + " " + text).strip(), ""

    def lines(self, s):
        f = font_for(s, self.done + self.tail)
        width = W * s["width"] / 100
        got = wrap(self.done + " " + self.tail, f, width)
        if len(got) > 12:
            # Forget old text exactly at a line break, so what is on screen keeps its wrapping.
            drop = len(" ".join(got[:6])) + 1
            flat = " ".join(self.done.split())
            if drop <= len(flat):
                self.done = flat[drop:]
        return [x for x in got if x][-s["lines"]:]


def draw(blocks, s):
    """blocks = [(lines, colour)]. Returns (RGBA strip 1920 px wide, top) or None."""
    rows = [(line, color) for lines, color in blocks for line in lines]
    if not rows:
        return None
    faces = [font_for(s, t) for t, _ in rows]
    f = faces[0]
    step = round(s["size"] * s["spacing"] / 100)
    asc, desc = f.getmetrics()
    pad = max(s["outline"] + 2, s["boxPad"] if s["box"] else 0,
              (s["shadowBlur"] * 2 + max(abs(s["shadowX"]), abs(s["shadowY"]))) if s["shadow"] else 0) + 4
    text_h = step * (len(rows) - 1) + asc + desc
    size = (W, text_h + 2 * pad)
    widths = [g.getlength(t) for g, (t, _) in zip(faces, rows)]
    area = W * s["width"] / 100
    left = (W - area) / 2

    def x_of(w):
        return {"esquerda": left, "direita": left + area - w}.get(s["align"], (W - w) / 2)

    def text(fill_of):
        im = Image.new("RGBA", size, (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        # Outlines first, so one line never paints over its neighbour.
        if s["outline"]:
            for i, (t, c) in enumerate(rows):
                d.text((x_of(widths[i]), pad + i * step), t, font=faces[i], fill=fill_of(None), stroke_width=s["outline"], stroke_fill=fill_of(None))
        for i, (t, c) in enumerate(rows):
            d.text((x_of(widths[i]), pad + i * step), t, font=faces[i], fill=fill_of(c))
        return im

    out = Image.new("RGBA", size, (0, 0, 0, 0))
    if s["box"]:
        wide, p = max(widths), s["boxPad"]
        x = x_of(wide)
        ImageDraw.Draw(out).rectangle([x - p, pad - p, x + wide + p, pad + text_h + p], fill=rgba(s["boxColor"], s["boxOpacity"]))
    if s["shadow"]:
        mask = text(lambda c: (255, 255, 255, 255)).getchannel("A")
        mask = ImageChops.offset(mask, s["shadowX"], s["shadowY"])
        if s["shadowBlur"]:
            mask = mask.filter(ImageFilter.GaussianBlur(s["shadowBlur"]))
        mask = mask.point(lambda v: v * s["shadowOpacity"] // 100)
        sh = Image.new("RGBA", size, rgba(s["shadowColor"])[:3] + (0,))
        sh.putalpha(mask)
        out = Image.alpha_composite(out, sh)
    out = Image.alpha_composite(out, text(lambda c: rgba(c or s["outlineColor"])))
    top = s["margin"] - pad if s["place"] == "cima" else H - s["margin"] - text_h - pad
    return out, max(-pad, min(H - 10, top))


def png(strip):
    buf = io.BytesIO()
    strip.save(buf, "PNG", compress_level=1)
    return buf.getvalue()


def frame(drawn):
    """Full 1920x1080 RGBA frame for NDI."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if drawn:
        im.paste(drawn[0], (0, drawn[1]))
    return im
