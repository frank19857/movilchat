"""Genera iconos, icono adaptativo y splash de MovilChat."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
RES = HERE / "android" / "app" / "src" / "main" / "res"
ASSETS = HERE / "assets"

MINT = (62, 224, 165)
CYAN = (41, 201, 214)
DARK = (7, 11, 20)
BG = (7, 11, 20)

DENSITIES = {
    "mdpi": 48,
    "hdpi": 72,
    "xhdpi": 96,
    "xxhdpi": 144,
    "xxxhdpi": 192,
}


def gradient(size: int) -> Image.Image:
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
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=radius, fill=255
    )
    return mask


def circle_mask(size: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    return mask


def bubble(size: int, color, width: int) -> Image.Image:
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    pad = round(size * 0.20)
    left, top, right, bottom = pad, pad, size - pad, size - round(size * 0.29)
    radius = round(size * 0.10)
    draw.rounded_rectangle(
        (left, top, right, bottom), radius=radius, outline=color, width=width
    )
    tail_x = left + round(size * 0.10)
    draw.polygon(
        [
            (tail_x, bottom - width),
            (tail_x + round(size * 0.14), bottom - width),
            (tail_x, bottom + round(size * 0.11)),
        ],
        fill=color,
    )
    dot_r = max(2, round(size * 0.032))
    cy = (top + bottom) // 2
    for cx in (size * 0.395, size * 0.50, size * 0.605):
        draw.ellipse((cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r), fill=color)
    return layer


def icon(size: int, radius_ratio: float = 0.22, round_icon: bool = False) -> Image.Image:
    base = gradient(size).convert("RGBA")
    mask = circle_mask(size) if round_icon else rounded_mask(size, round(size * radius_ratio))
    base.putalpha(mask)
    return Image.alpha_composite(base, bubble(size, DARK + (255,), max(2, round(size * 0.035))))


def foreground(size: int) -> Image.Image:
    """Glifo para el icono adaptativo: dentro de la zona segura (66%)."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    inner = round(size * 0.62)
    glyph = bubble(inner, DARK + (255,), max(3, round(size * 0.030)))
    offset = (size - inner) // 2
    canvas.alpha_composite(glyph, (offset, offset))
    return canvas


def splash(size: int = 1600) -> Image.Image:
    base = Image.new("RGBA", (size, size), BG + (255,))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    radius = size * 0.22
    ImageDraw.Draw(glow).ellipse(
        (size / 2 - radius, size / 2 - radius, size / 2 + radius, size / 2 + radius),
        fill=(62, 224, 165, 30),
    )
    base = Image.alpha_composite(base, glow.filter(ImageFilter.GaussianBlur(size * 0.035)))
    logo = icon(int(size * 0.30))
    base.alpha_composite(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
    return base


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon(1024).save(ASSETS / "icon-only.png", "PNG", optimize=True)
    splash().save(ASSETS / "splash.png", "PNG", optimize=True)

    for density, size in DENSITIES.items():
        folder = RES / f"mipmap-{density}"
        folder.mkdir(parents=True, exist_ok=True)
        icon(size).save(folder / "ic_launcher.png", "PNG", optimize=True)
        icon(size, round_icon=True).save(folder / "ic_launcher_round.png", "PNG", optimize=True)
        foreground(round(size / 48 * 108)).save(
            folder / "ic_launcher_foreground.png", "PNG", optimize=True
        )

    # Splash: fondo oscuro + icono centrado (sin deformar).
    old = RES / "drawable" / "splash.png"
    if old.exists():
        old.unlink()
    (RES / "drawable" / "splash.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<layer-list xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <item android:drawable="@color/splashBackground"/>\n'
        '    <item android:width="132dp" android:height="132dp" android:gravity="center"\n'
        '          android:drawable="@mipmap/ic_launcher"/>\n'
        "</layer-list>\n",
        encoding="utf-8",
    )

    # Fondo del icono adaptativo: degradado menta → cian.
    (RES / "drawable" / "ic_launcher_background.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<shape xmlns:android="http://schemas.android.com/apk/res/android"\n'
        '    android:shape="rectangle">\n'
        '    <gradient android:startColor="#3EE0A5" android:endColor="#29C9D6"\n'
        '        android:angle="315" android:type="linear" />\n'
        "</shape>\n",
        encoding="utf-8",
    )
    adaptive = RES / "mipmap-anydpi-v26" / "ic_launcher.xml"
    adaptive.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@drawable/ic_launcher_background"/>\n'
        '    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>\n'
        "</adaptive-icon>\n",
        encoding="utf-8",
    )
    round_adaptive = RES / "mipmap-anydpi-v26" / "ic_launcher_round.xml"
    round_adaptive.write_text(adaptive.read_text(encoding="utf-8"), encoding="utf-8")

    (RES / "values" / "colors.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<resources>\n"
        '    <color name="colorPrimary">#0B1322</color>\n'
        '    <color name="colorPrimaryDark">#070B14</color>\n'
        '    <color name="colorAccent">#3EE0A5</color>\n'
        '    <color name="splashBackground">#070B14</color>\n'
        "</resources>\n",
        encoding="utf-8",
    )
    (RES / "values" / "ic_launcher_background.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<resources>\n"
        '    <color name="ic_launcher_background">#3EE0A5</color>\n'
        "</resources>\n",
        encoding="utf-8",
    )

    print("Iconos y splash de MovilChat generados")


if __name__ == "__main__":
    main()
