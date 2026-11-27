"""Shareable image cards drawn with Pillow (crisp text, no AI image needed)."""

from __future__ import annotations

import io
import textwrap
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1350  # Instagram portrait size
TOP, BOTTOM = (255, 94, 137), (122, 64, 245)
WHITE = (255, 255, 255)
SOFT = (255, 255, 255, 215)

_FONT_CANDIDATES = {
    True: ["DejaVuSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    False: ["DejaVuSans.ttf", "Arial.ttf", "arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
}


@lru_cache(maxsize=32)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in _FONT_CANDIDATES[bold]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _gradient() -> Image.Image:
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        draw.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)))
    return img


def _centered(draw: ImageDraw.ImageDraw, y: int, text: str, f, fill=WHITE) -> int:
    box = draw.textbbox((0, 0), text, font=f)
    draw.text(((W - (box[2] - box[0])) / 2, y), text, font=f, fill=fill)
    return y + (box[3] - box[1])


def _wrapped(draw, y: int, text: str, f, width: int, fill=WHITE, gap: int = 14) -> int:
    for line in textwrap.wrap(text, width=width) or [""]:
        y = _centered(draw, y, line, f, fill) + gap
    return y


def compatibility_card(
    name_a: str, name_b: str, score: int, vibe: str, strengths: list[str], tip: str
) -> bytes:
    img = _gradient().convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle([60, 60, W - 60, H - 60], radius=48, fill=(255, 255, 255, 38))
    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)

    y = _centered(draw, 190, "COMPATIBILITY REPORT", font(40, True), SOFT) + 80
    y = _wrapped(draw, y, f"{name_a}  ♥  {name_b}", font(64, True), 24) + 50
    y = _centered(draw, y, f"{score}%", font(230, True)) + 110
    y = _wrapped(draw, y, vibe, font(46, True), 34) + 70

    for s in strengths[:3]:
        y = _wrapped(draw, y, f"✓ {s}", font(40), 40) + 16
    y += 60
    _wrapped(draw, y, f"Tip: {tip}", font(36), 46, SOFT)
    _centered(draw, H - 130, "made with LifeOS", font(30), SOFT)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    return buf.getvalue()
