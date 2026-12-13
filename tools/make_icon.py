"""Writes assets/roostfile.ico from the icon the window draws (desktop_app.app_icon), for Windows shortcuts.

Shortcuts point at start.cmd, which on its own shows the console's icon. install.ps1 and shortcuts.py
give them this file instead. Run again after changing app_icon:

    QT_QPA_PLATFORM=offscreen python tools/make_icon.py
"""
from io import BytesIO
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main():
    app = QApplication.instance() or QApplication([])
    import desktop_app
    pixmap = desktop_app.app_icon().pixmap(256, 256)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    pixmap.save(buffer, "PNG")
    image = Image.open(BytesIO(bytes(buffer.data()))).convert("RGBA")
    target = ROOT / "assets" / "roostfile.ico"
    image.save(target, format="ICO", sizes=SIZES)
    print(f"{target}  {target.stat().st_size} bytes")
    del app


if __name__ == "__main__":
    main()
