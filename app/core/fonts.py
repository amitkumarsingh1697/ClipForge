"""Fonts that people upload for the captions of a brand."""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from app.core.errors import ApiError
from app.services.transcriber import OWN_FONT

log = logging.getLogger(__name__)
MAX_FONT = 2_500_000
KINDS = (b"\x00\x01\x00\x00", b"OTTO", b"true")  # TrueType and OpenType. Not the compressed web formats
RESTRICTED = 0x0002  # OS/2 fsType: may not be embedded without the permission of its maker
CAPITALS = 0.626  # the height of the capitals in the standard font, as a share of its line


@dataclass(frozen=True)
class Font:
    data: bytes
    name: str
    scale: float


def check_font(data: bytes) -> Font:
    """The font under a name of our own, so that no font of the computer can take its place. `scale` makes its letters
    as tall as those of the standard font."""
    from fontTools.ttLib import TTFont

    if len(data) > MAX_FONT:
        raise ApiError(413, "too_large", "Fonts can be up to 2.5 MB.")
    if data[:4] not in KINDS:
        raise ApiError(415, "unsupported_type", "Use a TTF or OTF font file. Web fonts (WOFF) don't work here.")
    try:
        font = TTFont(io.BytesIO(data), lazy=True, recalcBBoxes=False, recalcTimestamp=False)
        names, os2, letters = font["name"], font["OS/2"], font.getBestCmap() or {}
        name = " ".join(str(names.getDebugName(16) or names.getDebugName(1) or "").split())[:60]
        restricted = os2.fsType & 0x000F == RESTRICTED
        capital = getattr(os2, "sCapHeight", 0) or font["head"].unitsPerEm * 0.7
        scale = CAPITALS * (os2.usWinAscent + os2.usWinDescent) / capital
        usable = sum(chr(c).isalpha() for c in letters) >= 20
        names.names = [n for n in names.names if n.nameID in (0, 5, 7, 8, 9, 13, 14)]  # copyright and licence stay
        for number, text in ((1, OWN_FONT), (2, "Regular"), (4, OWN_FONT), (6, OWN_FONT.replace(" ", ""))):
            names.setName(text, number, 3, 1, 0x409)
        out = io.BytesIO()
        font.save(out)
    except Exception as e:
        log.info("a font was refused: %s", e)
        raise ApiError(422, "invalid", "This font file is damaged or of a kind that can't be used.") from None
    if restricted:
        raise ApiError(422, "invalid", "The maker of this font doesn't allow it to be put into other files. Ask them for a licence "
                                       "and a font file that does.")
    if not usable:
        raise ApiError(422, "invalid", "This font has no letters, only symbols.")
    return Font(out.getvalue(), name or "Own font", round(min(2.0, max(0.7, scale)), 2))
