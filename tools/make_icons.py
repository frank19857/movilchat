"""Genera los iconos de MovilChat (PWA + app Android).

Uso:
    py tools/make_icons.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "frontend" / "static" / "icons"
OUT.mkdir(parents=True, exist_ok=True)

MINT = (62, 224, 165)
CYAN = (41, 201, 214)
DARK = (7, 11, 20)


def gradient(size: int) -> Image.Image:
    """Degradado diagonal menta → cian."""
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * size - 2)
            px[x, y] = (
                round(MINT[0] + (CYAN[0] - MINT[0]) * t),
                round(MINT[1] + (CYAN[1] - MINT[1]) * t),
                round(MINT[2] + (CYAN[2] - MINT[2]) * t),
            )
    return img


def rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def bubble(draw: ImageDraw.ImageDraw, size: int, color, width: int) -> None:
    """Bocadillo de chat centrado, con tres puntos."""
    pad = round(size * 0.22)
    left, top, right, bottom = pad, pad, size - pad, size - round(size * 0.30)
    radius = round(size * 0.09)
    draw.rounded_rectangle(
        (left, top, right, bottom), radius=radius, outline=color, width=width
    )
    # Rabito inferior izquierdo.
    tail_x = left + round(size * 0.10)
    tail_y = bottom
    draw.polygon(
        [
            (tail_x, tail_y - width),
            (tail_x + round(size * 0.13), tail_y - width),
            (tail_x, tail_y + round(size * 0.10)),
        ],
        fill=color,
    )
    dot_r = max(2, round(size * 0.030))
    cy = (top + bottom) // 2
    for i, cx in enumerate((size * 0.40, size * 0.50, size * 0.60)):
        draw.ellipse(
            (cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r), fill=color
        )


def make_icon(size: int, radius_ratio: float = 0.22, glyph_color=DARK) -> Image.Image:
    base = gradient(size).convert("RGBA")
    base.putalpha(rounded_mask(size, round(size * radius_ratio)))
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    bubble(draw, size, glyph_color + (255,), max(2, round(size * 0.035)))
    return Image.alpha_composite(base, layer)


def make_maskable(size: int) -> Image.Image:
    """Icono maskable: fondo a sangre y glifo dentro de la zona segura."""
    base = gradient(size).convert("RGBA")
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    inner = round(size * 0.78)
    off = (size - inner) // 2
    bubble(draw, inner, DARK + (255,), max(3, round(size * 0.030)))
    shifted = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shifted.alpha_composite(layer.crop((0, 0, inner, inner)), (off, off))
    return Image.alpha_composite(base, shifted)


def main() -> None:
    outputs = {
        "icon-192.png": make_icon(192),
        "icon-512.png": make_icon(512),
        "icon-maskable-512.png": make_maskable(512),
        "apple-touch-icon.png": make_icon(180, radius_ratio=0.0),
        "favicon-32.png": make_icon(32, radius_ratio=0.24),
        "favicon-16.png": make_icon(16, radius_ratio=0.24),
    }
    for name, image in outputs.items():
        image.save(OUT / name, "PNG", optimize=True)
        print(OUT / name)


if __name__ == "__main__":
    main()
