"""The report as a PDF, drawn from the same data as the page. How it looks is in report.typ."""
from __future__ import annotations

import json
import logging
import tempfile
import unicodedata
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import typst

from app.core import storage
from app.modules.reports.numbers import COUNTS, LABEL
from app.modules.reports.service import Page, total

log = logging.getLogger(__name__)
HERE = Path(__file__).parent
SCRIPTS = ("Devanagari", "Bengali", "Tamil", "Telugu", "Gujarati", "Gurmukhi", "Kannada", "Malayalam", "Oriya", "Arabic", "Hebrew", "Thai")


def day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def _number(n: int | None) -> str:
    return "–" if n is None else f"{n:,}"  # explained below the tables


def _clean(words: str) -> str:
    """Without emoji, which these fonts would show as empty boxes."""
    return "".join(c for c in words if unicodedata.category(c) != "So" and c not in "\ufe0f\u200d" and not
                   0x1F000 <= ord(c) <= 0x1FFFF).strip()


def _tiles(posts: list[dict]) -> list[list[str]]:
    tiles = [["Posts", f"{len(posts):,}", ""]]
    if len({x["platform"] for x in posts}) > 1:  # YouTube's rules don't allow adding its numbers to those of others
        return tiles
    for what in ("views", "likes", "comments", "shares"):
        n, known = total(posts, what)
        tiles.append([what.capitalize(), _number(n), "" if known == len(posts) or n is None else f"from {known} of {len(posts)} posts"])
    return tiles


def _data(p: Page) -> dict:
    r, posts, zone = p.report, p.posts, ZoneInfo(p.report.timezone)
    about = [p.client, f"{day(r.first_day)} to {day(r.last_day)}" if r.first_day != r.last_day else day(r.first_day)]
    about += [f"Campaign: {p.campaign}"] if p.campaign else []
    about += [f"Only {LABEL[r.platform]}"] if r.platform else []
    by = {k: some for k in LABEL if (some := [x for x in posts if x["platform"] == k])}
    partly = {(k, c) for k, some in by.items() for c in COUNTS if 0 < total(some, c)[1] < len(some)}
    at = r.captured_at.astimezone(zone)
    return {
        "title": _clean(r.title), "agency": _clean(p.agency), "client": _clean(p.client), "color": p.color,
        "note": _clean(r.note) if r.note else None, "about": [_clean(x) for x in about], "scripts": SCRIPTS,
        "counts": [c.capitalize() for c in COUNTS], "tiles": _tiles(posts), "partly": bool(partly),
        "platforms": [[LABEL[k], str(len(some)), *(_number(total(some, c)[0]) + "*" * ((k, c) in partly) for c in COUNTS)]
                      for k, some in by.items()],
        "posts": [[_clean(x["title"]), LABEL[x["platform"]], day(datetime.fromisoformat(x["published_at"]).astimezone(zone).date()),
                   *(_number(x[c]) for c in COUNTS)] for x in posts],
        "missing": [_clean(f"{x['title']} ({LABEL[x['platform']]}): {x['missing']}") for x in posts if x["missing"]],
        "source": f"The numbers come from the platforms themselves, as they were on {day(at.date())} at {at:%H:%M} ({r.timezone}). "
                  "A dash means that a platform does not share this number. Instagram's numbers can be two days behind."}


def draw(p: Page) -> bytes:
    data = _data(p)
    with tempfile.TemporaryDirectory(prefix="report-") as folder:  # Typst reads no file outside of it
        root = Path(folder)
        (root / "report.typ").write_bytes((HERE / "report.typ").read_bytes())
        logos = {}
        for name, key in (("brand_logo", p.brand_logo), ("agency_logo", p.agency_logo)):
            logos[name] = f"{name}.png" if key else None
            if key:
                (root / f"{name}.png").write_bytes(storage.read(key))

        def pdf(pictures: dict) -> bytes:
            return typst.compile(root / "report.typ", root=root, font_paths=[HERE / "fonts"], format="pdf",
                                 sys_inputs={"data": json.dumps(data | pictures)})
        try:
            return pdf(logos)
        except typst.TypstError:
            if not any(logos.values()):
                raise
            log.warning("a logo could not be drawn, so the report has none")
            return pdf(dict.fromkeys(logos))
