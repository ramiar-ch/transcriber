#!/usr/bin/env python3
"""Draw the extension icons. No third-party image library required."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path


def write_png(path: Path, size: int) -> None:
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            raw.extend(pixel(x, y, size))
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr(size)) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def ihdr(size: int) -> bytes:
    return struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)


def chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def pixel(x: int, y: int, size: int) -> bytes:
    pad = max(1, size // 16)
    if x < pad or y < pad or x >= size - pad or y >= size - pad:
        return b"\x00\x00\x00\x00"
    radius = size * 0.22
    cx = cy = (size - 1) / 2
    distance = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
    if distance <= radius:
        return bytes((226, 75, 59, 255))
    corner = size * 0.22
    inset_x = min(x, size - 1 - x)
    inset_y = min(y, size - 1 - y)
    if inset_x < corner and inset_y < corner:
        if (corner - inset_x) ** 2 + (corner - inset_y) ** 2 > corner ** 2:
            return b"\x00\x00\x00\x00"
    return bytes((30, 26, 22, 255))


def main() -> None:
    folder = Path(__file__).resolve().parents[1] / "extension" / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 128):
        write_png(folder / f"icon{size}.png", size)


if __name__ == "__main__":
    main()
