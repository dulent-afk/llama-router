"""Genera icon.ico para el ejecutable (script de compilacion)."""
import os

from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")

BG = (30, 30, 34)
PANEL = (38, 38, 44)
GREEN = (46, 160, 67)
AMBER = (210, 153, 34)


def make(size):
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = max(3, int(s * 0.18))
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=r, fill=BG)
    # marco interior
    pad = int(s * 0.10)
    d.rounded_rectangle((pad, pad, s - pad, s - pad), radius=max(2, int(s * 0.12)),
                        fill=PANEL)
    # triangulo play (router arrancando)
    cx, cy = s / 2, s / 2
    tw, th = s * 0.20, s * 0.24
    d.polygon([(cx - tw * 0.7, cy - th), (cx - tw * 0.7, cy + th),
               (cx + tw, cy)], fill=GREEN)
    # punto de estado
    dot_r = max(1, int(s * 0.075))
    d.ellipse((s - pad - dot_r * 2.2, pad + dot_r * 0.4,
               s - pad - dot_r * 0.2, pad + dot_r * 2.4), fill=AMBER)
    return img


sizes = [16, 24, 32, 48, 64, 128, 256]
imgs = [make(s) for s in sizes]
imgs[-1].save(OUT, format="ICO", sizes=[(s, s) for s in sizes])
print("icono:", OUT, os.path.getsize(OUT), "bytes")
