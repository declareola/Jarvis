"""Generate JARVIS PWA icons with the standard library only (no Pillow).

Draws a dark rounded disc with an arc-reactor-style ring and a J core.
Run: python scripts/make_pwa_icons.py  ->  frontend/icons/*.png
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "frontend" / "icons"

BG = (11, 18, 32)        # #0b1220
RING = (87, 199, 255)    # #57c7ff
CORE = (230, 237, 247)   # #e6edf7


def _chunk(kind: bytes, data: bytes) -> bytes:
    chunk = kind + data
    return struct.pack(">I", len(data)) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)


def write_png(path: Path, size: int, rows: list[bytes]) -> None:
    raw = b"".join(b"\x00" + row for row in rows)
    png = b"\x89PNG\r\n\x1a\n"
    png += _chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    png += _chunk(b"IDAT", zlib.compress(raw, 9))
    png += _chunk(b"IEND", b"")
    path.write_bytes(png)


J_BITMAP = [
    "#####",
    "....#",
    "....#",
    "....#",
    "....#",
    "#...#",
    ".###.",
]


def render(size: int) -> list[bytes]:
    rows: list[bytes] = []
    cx = cy = (size - 1) / 2.0
    radius = size * 0.34
    thickness = size * 0.042
    # Blocky J letterform centred inside the ring.
    cell = size * 0.052
    j_w = 5 * cell
    j_h = 7 * cell
    j_left = cx - j_w / 2.0
    j_top = cy - j_h / 2.0
    for y in range(size):
        row = bytearray()
        for x in range(size):
            dx, dy = x - cx, y - cy
            dist = (dx * dx + dy * dy) ** 0.5
            color = BG
            if abs(dist - radius) <= thickness:
                color = RING
            col = int((x - j_left) / cell) if cell else -1
            line = int((y - j_top) / cell) if cell else -1
            if 0 <= line < 7 and 0 <= col < 5 and J_BITMAP[line][col] == "#":
                color = CORE
            row += bytes(color)
        rows.append(bytes(row))
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size in [("icon-512.png", 512), ("icon-192.png", 192), ("apple-touch-icon.png", 180)]:
        target = OUT / name
        write_png(target, size, render(size))
        print(f"wrote {target} ({size}x{size})")


if __name__ == "__main__":
    main()
