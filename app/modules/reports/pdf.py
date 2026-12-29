"""The report as a PDF, drawn from the same data as the page."""
from __future__ import annotations

import io
import logging
import unicodedata
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fpdf import FPDF
from fpdf.enums import TableBordersLayout, XPos, YPos
from fpdf.fonts import FontFace

from app.core import storage
from app.modules.reports.numbers import COUNTS, LABEL
from app.modules.reports.service import Page, total

log = logging.getLogger(__name__)
FONTS = Path(__file__).parent / "fonts"
# For letters that Inter doesn't have, such as Hindi. The hosted image installs them (Dockerfile.hosted)
MORE = [Path("/usr/share/fonts/truetype/noto") / f"NotoSans{x}-Regular.ttf" for x in (
    "Devanagari", "Bengali", "Tamil", "Telugu", "Gujarati", "Gurmukhi", "Kannada", "Malayalam", "Oriya", "Arabic", "Hebrew", "Thai")]
INK, SOFT, LINE = (24, 24, 30), (95, 95, 108), (222, 222, 228)
WIDTH = 210 - 2 * 16


def day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def _number(n: int | None) -> str:
    return "–" if n is None else f"{n:,}"  # explained below the tables


def _rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


class _Paper(FPDF):
    def __init__(self, page: Page):
        super().__init__(format="A4")
        self.page_, self.color = page, _rgb(page.color)
        self.set_margins(16, 20, 16)
        self.set_auto_page_break(True, 20)
        self.set_title(self.clean(page.report.title))
        self.set_author(self.clean(page.agency))
        self.set_creator("ClipForge")
        for style, name in (("", "Regular"), ("B", "Bold")):
            self.add_font("Inter", style, FONTS / f"Inter-{name}.ttf")
        others = [p for p in MORE if p.is_file()]
        for p in others:
            self.add_font(p.stem, "", p)
        if others:
            self.set_fallback_fonts([p.stem for p in others], exact_match=False)
        self.set_text_shaping(True)

    @staticmethod
    def clean(words: str) -> str:
        """Without emoji, which these fonts would show as empty boxes."""
        return "".join(c for c in words if unicodedata.category(c) != "So" and c not in "\ufe0f\u200d" and not
                       0x1F000 <= ord(c) <= 0x1FFFF).strip()

    def say(self, words: str, size: float = 10, bold: bool = False, color: tuple = INK, after: float = 0) -> None:
        self.set_font("Inter", "B" if bold else "", size)
        self.set_text_color(*color)
        self.multi_cell(0, size * 0.5, self.clean(words), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="L")
        self.ln(after)

    def header(self) -> None:
        self.set_fill_color(*self.color)
        self.rect(0, 0, 210, 4, style="F")

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font("Inter", "", 8)
        self.set_text_color(*SOFT)
        self.cell(WIDTH / 2, 5, self.clean(f"Prepared by {self.page_.agency}"))
        self.cell(WIDTH / 2, 5, f"{self.page_no()} / {{nb}}", align="R")

    def picture(self, key: str | None, x: float, y: float, w: float, h: float, right: bool = False) -> bool:
        if key is None:
            return False
        try:
            self.image(io.BytesIO(storage.read(key)), x, y, w, h, keep_aspect_ratio=True)
            return True
        except Exception as e:  # a strange picture must not stop the report
            log.warning("a logo could not be drawn: %s", type(e).__name__)
            return False


def _tiles(pdf: _Paper, posts: list[dict]) -> None:
    tiles = [("Posts", f"{len(posts):,}", "")]
    for what in ("views", "likes", "comments", "shares"):
        n, known = total(posts, what)
        tiles.append((what.capitalize(), _number(n), "" if known == len(posts) or n is None else f"from {known} of {len(posts)} posts"))
    y, w = pdf.get_y(), (WIDTH - 4 * 3) / 5
    for i, (name, n, hint) in enumerate(tiles):
        x = 16 + i * (w + 3)
        pdf.set_draw_color(*LINE)
        pdf.rect(x, y, w, 23, style="D", round_corners=True, corner_radius=2)
        for dy, words, size, bold, color in ((3, name, 8.5, False, SOFT), (8.5, n, 15, True, INK), (16.5, hint, 6.5, False, SOFT)):
            pdf.set_xy(x + 3, y + dy)
            pdf.set_font("Inter", "B" if bold else "", size)
            pdf.set_text_color(*color)
            pdf.cell(w - 4, 5, words)
    pdf.set_xy(16, y + 29)


def _table(pdf: _Paper, head: list[str], widths: tuple[int, ...], rows: list[list[str]], left: int) -> None:
    """The first `left` columns are words, the others numbers."""
    pdf.set_font("Inter", "", 8.5)
    pdf.set_text_color(*INK)
    pdf.set_draw_color(*LINE)
    with pdf.table(col_widths=widths, line_height=5, padding=(1.4, 1.5), borders_layout=TableBordersLayout.HORIZONTAL_LINES,
                   text_align=["LEFT"] * left + ["RIGHT"] * (len(head) - left),
                   headings_style=FontFace(emphasis="BOLD", color=SOFT)) as t:
        for cells in (head, *rows):
            row = t.row()
            for c in cells:
                row.cell(pdf.clean(c))
    pdf.ln(7)


def draw(p: Page) -> bytes:
    pdf, r, posts = _Paper(p), p.report, p.posts
    zone = ZoneInfo(r.timezone)
    pdf.add_page()
    if pdf.picture(p.brand_logo, 16, 14, 45, 16):
        pdf.set_y(36)
    pdf.say(r.title, 20, bold=True, after=1.5)
    about = [p.client, f"{day(r.first_day)} to {day(r.last_day)}" if r.first_day != r.last_day else day(r.first_day)]
    about += [f"Campaign: {p.campaign}"] if p.campaign else []
    about += [f"Only {LABEL[r.platform]}"] if r.platform else []
    pdf.say("  ·  ".join(about), 10, color=SOFT, after=5)
    if r.note:
        pdf.say(r.note, 10, after=5)
    if not posts:
        pdf.say("Nothing was posted in this time.", 11)
        return bytes(pdf.output())

    _tiles(pdf, posts)
    by = {k: [x for x in posts if x["platform"] == k] for k in LABEL}
    pdf.say("By platform", 12, bold=True, after=2)
    _table(pdf, ["Platform", "Posts", *(c.capitalize() for c in COUNTS)], (24, 12, 16, 16, 18, 16, 16),
           [[LABEL[k], str(len(some)), *(_number(total(some, c)[0]) + ("*" if 0 < total(some, c)[1] < len(some) else "") for c in COUNTS)]
            for k, some in by.items() if some], 1)
    pdf.say("Posts", 12, bold=True, after=2)
    _table(pdf, ["Title", "Platform", "Posted", *(c.capitalize() for c in COUNTS)], (56, 20, 24, 16, 14, 20, 15, 14),
           [[x["title"], LABEL[x["platform"]], day(datetime.fromisoformat(x["published_at"]).astimezone(zone).date()),
             *(_number(x[c]) for c in COUNTS)] for x in posts], 3)
    if any(0 < total(some, c)[1] < len(some) for some in by.values() if some for c in COUNTS):
        pdf.say("* Some posts are not in this sum, because their number was not given.", 8, color=SOFT, after=2)
    missing = [x for x in posts if x["missing"]]
    if missing:
        pdf.say("Missing numbers", 12, bold=True, after=1)
        for x in missing:
            pdf.say(f"{x['title']} ({LABEL[x['platform']]}): {x['missing']}", 8.5, color=SOFT, after=0.5)
        pdf.ln(3)
    at = r.captured_at.astimezone(zone)
    pdf.say(f"The numbers come from the platforms themselves, as they were on {day(at.date())} at {at:%H:%M} ({r.timezone}). A dash means "
            "that a platform does not share this number. Instagram's numbers can be two days behind.", 8, color=SOFT)
    if p.agency_logo and pdf.get_y() < 250:
        pdf.picture(p.agency_logo, 16, pdf.get_y() + 5, 30, 11)
    return bytes(pdf.output())
