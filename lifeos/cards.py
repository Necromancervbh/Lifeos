"""Shareable image cards drawn with Pillow (crisp text, no AI image needed)."""

from __future__ import annotations

import io
import textwrap
from datetime import date, timedelta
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


def _background(art: bytes | None) -> Image.Image:
    """AI art (cover-cropped and darkened for legibility) or the default gradient."""
    if art:
        try:
            src = Image.open(io.BytesIO(art)).convert("RGB")
            scale = max(W / src.width, H / src.height)
            src = src.resize((round(src.width * scale), round(src.height * scale)))
            left, top = (src.width - W) // 2, (src.height - H) // 2
            src = src.crop((left, top, left + W, top + H)).convert("RGBA")
            return Image.alpha_composite(src, Image.new("RGBA", (W, H), (20, 0, 40, 120)))
        except Exception:
            pass  # unreadable image: fall back to the gradient
    return _gradient().convert("RGBA")


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def compatibility_card(
    name_a: str, name_b: str, score: int, vibe: str, strengths: list[str], tip: str,
    background: bytes | None = None,
) -> bytes:
    img = _background(background)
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
    return _png(img)


def _mood_color(m: float) -> tuple[int, int, int]:
    """1 = red, 5.5 = amber, 10 = green."""
    t = (max(1.0, min(10.0, m)) - 1) / 9
    if t < 0.5:
        a, b, k = (239, 83, 80), (255, 183, 77), t / 0.5
    else:
        a, b, k = (255, 183, 77), (102, 187, 106), (t - 0.5) / 0.5
    return tuple(int(x + (y - x) * k) for x, y in zip(a, b))


def mood_chart(moods: dict[str, float], end: date, days: int = 30) -> bytes:
    """Line chart of daily average mood (1-10) for the `days` days ending at `end`."""
    cw, ch = 1080, 720
    left, right, top, bottom = 110, 50, 175, 100
    img = Image.new("RGB", (cw, ch), (24, 20, 40))
    d = ImageDraw.Draw(img)
    d.text((left, 40), "Mood Mirror", font=font(48, True), fill=WHITE)
    vals = list(moods.values())
    sub = f"last {days} days" + (f"  ·  average {sum(vals) / len(vals):.1f}/10" if vals else "  ·  no entries yet")
    d.text((left, 98), sub, font=font(28), fill=(190, 180, 220))

    pw, ph = cw - left - right, ch - top - bottom
    y_of = lambda m: top + ph - (m - 1) / 9 * ph  # noqa: E731
    for m in (1, 4, 7, 10):
        y = y_of(m)
        d.line([(left, y), (cw - right, y)], fill=(60, 55, 85), width=2)
        d.text((left - 50, y - 16), str(m), font=font(26), fill=(160, 150, 190))

    start = end - timedelta(days=days - 1)
    x_of = lambda i: left + i * pw / max(1, days - 1)  # noqa: E731
    for i in range(0, days, 7):
        day = start + timedelta(days=i)
        d.text((x_of(i) - 30, ch - bottom + 20), day.strftime("%d %b"), font=font(22), fill=(160, 150, 190))

    points = []
    for i in range(days):
        key = (start + timedelta(days=i)).isoformat()
        if key in moods:
            points.append((x_of(i), y_of(moods[key]), moods[key]))
    for (x1, y1, _), (x2, y2, _) in zip(points, points[1:]):
        d.line([(x1, y1), (x2, y2)], fill=(180, 160, 255), width=5)
    for x, y, m in points:
        d.ellipse([x - 11, y - 11, x + 11, y + 11], fill=_mood_color(m), outline=WHITE, width=3)
    return _png(img)
