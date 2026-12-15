from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

# Configure headless Qt before importing QtGui
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage

ROOT = Path(__file__).resolve().parents[1]
ICONS_DIR = ROOT / "icons"
PNG_PATH = ICONS_DIR / "whiskipedia.png"
ICO_PATH = ICONS_DIR / "whiskipedia.ico"
ICNS_PATH = ICONS_DIR / "whiskipedia.icns"
MAC_ICNS_PATH = ROOT / "Whiskipedia.app" / "Contents" / "Resources" / "whiskipedia.icns"

# Multi resolution targets for Windows ICO and macOS ICNS containers
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
ICNS_TYPES = (
    (b"ic07", 128),
    (b"ic08", 256),
    (b"ic09", 512),
    (b"ic10", 1024),
)


# Scales the master PNG into PNG bytes at a given square pixel size
def render_png_bytes(master: QImage, size: int) -> bytes:
    if master.width() == size and master.height() == size:
        img = master.convertToFormat(QImage.Format.Format_ARGB32)
    else:
        img = master.scaled(
            size,
            size,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ).convertToFormat(QImage.Format.Format_ARGB32)

    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


# Packs PNG frames into a standard multi size Windows ICO file
def build_ico(frames: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = []
    payloads = []
    for size, data in frames:
        dim = 0 if size >= 256 else size
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        payloads.append(data)
        offset += len(data)
    return header + b"".join(entries) + b"".join(payloads)


# Packs PNG frames into an Apple ICNS icon bundle
def build_icns(master: QImage) -> bytes:
    chunks = []
    for code, size in ICNS_TYPES:
        data = render_png_bytes(master, size)
        chunks.append(code + struct.pack(">I", len(data) + 8) + data)
    body = b"".join(chunks)
    return b"icns" + struct.pack(">I", len(body) + 8) + body


# Generates ICO and ICNS assets from the master whiskipedia PNG
def main() -> int:
    app = QGuiApplication(sys.argv)
    master = QImage(str(PNG_PATH))
    if master.isNull():
        raise SystemExit(f"Invalid PNG: {PNG_PATH}")

    ico_frames = [(size, render_png_bytes(master, size)) for size in ICO_SIZES]
    ICO_PATH.write_bytes(build_ico(ico_frames))
    print(f"Wrote {ICO_PATH.relative_to(ROOT)} ({ICO_PATH.stat().st_size} bytes)")

    icns_data = build_icns(master)
    ICNS_PATH.write_bytes(icns_data)
    print(f"Wrote {ICNS_PATH.relative_to(ROOT)} ({ICNS_PATH.stat().st_size} bytes)")

    if MAC_ICNS_PATH.parent.exists():
        MAC_ICNS_PATH.write_bytes(icns_data)
        print(f"Synced {MAC_ICNS_PATH.relative_to(ROOT)}")

    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
