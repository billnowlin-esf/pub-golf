#!/usr/bin/env python3
"""Draw placeholder app icons in the theme colour from app.json.

  python3 scripts/make_icons.py            # writes static/app/icons/*.png

Writes icon-192.png, icon-512.png (rounded square, transparent corners),
icon-maskable-512.png (full bleed, mark inside the safe zone) and
apple-touch-icon.png (180px, full bleed: iOS rounds it). Replace them with
real artwork whenever you like; keep the file names and sizes.

Pure Python (zlib + struct), so it runs anywhere without Pillow.
"""

from __future__ import annotations

import json
import math
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "app" / "icons"


def _hex(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def _clamp(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def _rounded_rect_sdf(x: float, y: float, half: float, radius: float) -> float:
    qx, qy = abs(x) - half + radius, abs(y) - half + radius
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    return outside + min(max(qx, qy), 0.0) - radius


def draw(size: int, theme: tuple[int, int, int], *, full_bleed: bool, mark_scale: float) -> bytes:
    """RGBA rows for one icon: background shape plus a white ring-and-dot mark."""
    c = size / 2
    half = size / 2
    corner = size * 0.22
    ring_r, ring_w, dot_r = size * 0.30 * mark_scale, size * 0.075 * mark_scale, size * 0.09 * mark_scale
    rows = bytearray()
    for j in range(size):
        rows.append(0)  # PNG filter: none
        y = j + 0.5 - c
        for i in range(size):
            x = i + 0.5 - c
            bg = 1.0 if full_bleed else _clamp(0.5 - _rounded_rect_sdf(x, y, half, corner))
            d = math.hypot(x, y)
            ring = _clamp(0.5 - (abs(d - ring_r) - ring_w / 2))
            dot = _clamp(0.5 - (d - dot_r))
            white = max(ring, dot)
            r, g, b = (round(t + (255 - t) * white) for t in theme)
            rows += bytes((r, g, b, round(255 * max(bg, white * bg))))
    return bytes(rows)


def png(size: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main() -> int:
    theme = _hex(json.loads((ROOT / "app.json").read_text())["theme_color"])
    OUT.mkdir(parents=True, exist_ok=True)
    specs = {
        "icon-192.png": (192, False, 1.0),
        "icon-512.png": (512, False, 1.0),
        "icon-maskable-512.png": (512, True, 0.8),  # mark stays inside the 80% safe zone
        "apple-touch-icon.png": (180, True, 0.9),
    }
    for name, (size, full_bleed, scale) in specs.items():
        (OUT / name).write_bytes(png(size, draw(size, theme, full_bleed=full_bleed, mark_scale=scale)))
        print(f"wrote {OUT.relative_to(ROOT) / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
