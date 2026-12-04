"""Arranca MovilChat en local y muestra la URL y un QR para el móvil.

Uso:
    py serve.py                 # http://localhost:8000
    py serve.py --port 8010
    py serve.py --host 0.0.0.0  # accesible desde la red local
"""
from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

import qrcode
import uvicorn

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def lan_ip() -> str:
    """IP local usada para salir a la red (sin enviar tráfico real)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def show_qr(url: str) -> None:
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    try:
        qr.print_ascii(invert=True)
    except UnicodeEncodeError:
        print("(No se pudo dibujar el QR en esta consola)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor de MovilChat")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-qr", action="store_true", help="No mostrar el QR")
    parser.add_argument("--reload", action="store_true", help="Recarga automática (desarrollo)")
    args = parser.parse_args()

    local = f"http://localhost:{args.port}"
    ip = lan_ip()
    network = f"http://{ip}:{args.port}"

    print()
    print("=" * 58)
    print("  MovilChat - Chat privado con usuario y contrasena")
    print("=" * 58)
    print(f"  Local:  {local}")
    print(f"  Red:    {network}")
    print()
    print("  Abre la URL en el movil (misma wifi) o escanea el QR.")
    print("  Crea una cuenta y comparte tu usuario para chatear.")
    print()

    if not args.no_qr:
        show_qr(network)
        print()

    uvicorn.run(
        "backend.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
