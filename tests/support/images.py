"""Minimal PNG and icon fixture builders for launcher and hygiene tests."""

from __future__ import annotations

import base64
import struct
import zlib

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)
PNG_1X1_OTHER = PNG_1X1 + b"other"


def make_png(width: int = 2, height: int = 2, extra_chunks=()) -> bytes:
    """Create a valid minimal PNG with optional extra chunks (e.g. tEXt metadata)."""

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    idat = zlib.compress(raw)
    body = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
    for ctype, payload in extra_chunks:
        body += chunk(ctype, payload)
    body += chunk(b"IDAT", idat) + chunk(b"IEND", b"")
    return body
