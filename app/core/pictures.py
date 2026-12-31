"""Logos and covers that people upload."""
from __future__ import annotations

import struct

from app.core.errors import ApiError

MAX_LOGO = 2 * 1024 * 1024
MAX_COVER = 2_500_000  # the web app makes larger ones smaller first


def check_logo(data: bytes) -> None:
    """Reads the header only. The picture itself is opened by the worker, not by the web server."""
    if len(data) > MAX_LOGO:
        raise ApiError(413, "too_large", "Logos can be up to 2 MB.")
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ApiError(415, "unsupported_type", "Use a PNG picture for the logo.")
    width, height = struct.unpack(">II", data[16:24])
    if not (16 <= width <= 4000 and 16 <= height <= 4000):
        raise ApiError(422, "invalid", "The logo must be between 16 and 4000 pixels wide and high.")


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    """Out of the header: its parts follow each other until the one with the size."""
    at = 2
    while at + 9 <= len(data) and data[at] == 0xFF:
        kind, length = data[at + 1], int.from_bytes(data[at + 2:at + 4], "big")
        if kind in (0xC0, 0xC1, 0xC2):
            height, width = struct.unpack(">HH", data[at + 5:at + 9])
            return width, height
        if length < 2:
            return None
        at += 2 + length
    return None


def check_cover(data: bytes) -> None:
    if len(data) > MAX_COVER:
        raise ApiError(413, "too_large", "Covers can be up to 2.5 MB.")
    size = _jpeg_size(data) if data[:3] == b"\xff\xd8\xff" else None
    if size is None:
        raise ApiError(415, "unsupported_type", "Use a JPEG picture for the cover.")
    if not all(200 <= x <= 4000 for x in size):
        raise ApiError(422, "invalid", "The cover must be between 200 and 4000 pixels wide and high.")
