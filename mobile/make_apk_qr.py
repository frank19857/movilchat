"""Genera el QR de descarga del APK publicado en GitHub Releases.

Uso:
    py mobile/make_apk_qr.py [url]
"""
from __future__ import annotations

import sys
from pathlib import Path

import qrcode
from qrcode.constants import ERROR_CORRECT_M

DEFAULT_URL = (
    "https://github.com/frank19857/movilchat/releases/download/v1.0/MovilChat-1.0.apk"
)

ROOT = Path(__file__).resolve().parent.parent
OUTS = [ROOT / "MovilChat-APK-QR.png", Path.home() / "Desktop" / "MovilChat-APK-QR.png"]


def main() -> None:
    url = (sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL).strip()
    qr = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M, box_size=14, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    image = qr.make_image(fill_color="#070b14", back_color="#ffffff").convert("RGB")
    image = image.resize((900, 900))
    for path in OUTS:
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, "PNG", optimize=True)
        print(path)
    print(f"URL: {url}")


if __name__ == "__main__":
    main()
