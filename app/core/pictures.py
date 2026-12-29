"""Logos that people upload."""
from __future__ import annotations

import struct

from app.core.errors import ApiError

MAX_LOGO = 2 * 1024 * 1024


def check_logo(data: bytes) -> None:
    """Reads the header only. The picture itself is opened by the worker, not by the web server."""
    if len(data) > MAX_LOGO:
        raise ApiError(413, "too_large", "Logos can be up to 2 MB.")
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ApiError(415, "unsupported_type", "Use a PNG picture for the logo.")
    width, height = struct.unpack(">II", data[16:24])
    if not (16 <= width <= 4000 and 16 <= height <= 4000):
        raise ApiError(422, "invalid", "The logo must be between 16 and 4000 pixels wide and high.")
