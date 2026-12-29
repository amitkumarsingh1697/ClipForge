"""Reports for clients: what was posted in some days and how it did, in the client's own look."""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import secrets
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update

from app.config import get_settings
from app.core import rate_limit
from app.core.context import Context
from app.core.errors import ApiError
from app.core.mail import require_mail
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.analytics.collect import keep
from app.modules.audit.service import record
from app.modules.brands.models import Brand
from app.modules.campaigns.models import Campaign
from app.modules.clients import service as clients
from app.modules.clients.models import Client
from app.modules.content.models import Clip, ContentProject
from app.modules.identity.service import Mail
from app.modules.posts.models import Post
from app.modules.reports import numbers
from app.modules.reports.models import Report, ReportLink
from app.modules.reports.numbers import COUNTS, LABEL, Numbers
from app.modules.social import service as social
from app.modules.social.models import SocialAccount
from app.modules.social.platforms import base
from app.modules.workspaces.models import Organization

log = logging.getLogger(__name__)
LEASE, AGAIN, TRIES = timedelta(minutes=10), timedelta(minutes=1), 3
MOST_POSTS, MOST_DAYS = 500, 366
DAY = 86_400
COLOR = "#6D3FE0"  # when the brand has none


@dataclass
class Page:
    """All that a report shows, on the page, in the PDF and in the CSV."""
    report: Report
    agency: str
    agency_logo: str | None
    client: str
    brand_logo: str | None
    color: str
    campaign: str | None
    posts: list[dict]


def _now() -> datetime:
    return datetime.now(UTC)


def _hash(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


# ---------------------------------------------------------------- the agency's side
def _seen(ctx: Context):
    """People of the client see a report when it was sent, not while the agency still works on it."""
    q = select(Report).where(Report.client_id.in_(clients.visible_ids(ctx)))
    return q.where(Report.sent_at.is_not(None)) if ctx.is_external else q


def _load(s: TenantSession, ctx: Context, report_id: uuid.UUID, lock: bool = False) -> Report:
    q = _seen(ctx).where(Report.id == report_id)
    row = s.scalar(q.with_for_update() if lock else q)
    if row is None:
        raise ApiError(404, "not_found", "This report was not found.")
    return row


def listing(ctx: Context, limit: int, after: tuple[datetime, uuid.UUID] | None, client_id: uuid.UUID | None) -> list[Report]:
    q = _seen(ctx)
    if client_id:
        q = q.where(Report.client_id == client_id)
    if after:
        made, last = after
        q = q.where((Report.created_at < made) | (Report.created_at == made) & (Report.id < last))
    with ctx.session() as s:
        return list(s.scalars(q.order_by(Report.created_at.desc(), Report.id.desc()).limit(limit)))


def check_choice(s: TenantSession, client_id: uuid.UUID, campaign_id: uuid.UUID | None, brand_id: uuid.UUID | None) -> None:
    for model, wanted, name in ((Campaign, campaign_id, "campaign"), (Brand, brand_id, "brand")):
        if wanted and not s.scalar(select(model.id).where(model.id == wanted, model.client_id == client_id)):
            raise ApiError(404, "not_found", f"This client has no such {name}.")


def look(s: TenantSession, client_id: uuid.UUID, campaign_id: uuid.UUID | None) -> uuid.UUID | None:
    """The brand of the campaign, or the client's first one."""
    if campaign_id:
        return s.scalar(select(Campaign.brand_id).where(Campaign.id == campaign_id))
    return s.scalar(select(Brand.id).where(Brand.client_id == client_id).order_by(Brand.created_at, Brand.id).limit(1))


def too_many(s: TenantSession, row: Report) -> bool:
    return s.scalar(select(func.count()).select_from(_posts(row).subquery())) > MOST_POSTS


def create(ctx: Context, client_id: uuid.UUID, first_day: date, last_day: date, values: dict[str, Any]) -> Report:
    """The courier asks the platforms, usually within seconds."""
    rate_limit.hit("reports", str(ctx.org_id), 300, DAY)
    with ctx.session() as s:
        client = clients.load(s, ctx, client_id)
        zone = client.timezone or s.scalar(select(Organization.timezone))
        if last_day > datetime.now(ZoneInfo(zone)).date():
            raise ApiError(422, "invalid", "A report can't reach into the future.", fields={"last_day": "is in the future"})
        if not timedelta(0) <= last_day - first_day < timedelta(days=MOST_DAYS):
            raise ApiError(422, "invalid", "Choose between one day and one year.", fields={"last_day": "is too early or too late"})
        check_choice(s, client_id, values.get("campaign_id"), values.get("brand_id"))
        brand_id = values.get("brand_id") or look(s, client_id, values.get("campaign_id"))
        row = Report(client_id=client_id, first_day=first_day, last_day=last_day, timezone=zone, created_by=ctx.user_id,
                     **values | {"brand_id": brand_id})
        s.add(row)
        s.flush()
        if too_many(s, row):
            raise ApiError(422, "invalid", f"There are more than {MOST_POSTS} posts in these days. Choose fewer.",
                           fields={"last_day": "too many posts"})
        record(s, ctx, "report.created", "report", row.id, client_id=client_id, title=row.title)
        return row


def remove(ctx: Context, report_id: uuid.UUID) -> None:
    """Its links stop working."""
    with ctx.session() as s:
        row = _load(s, ctx, report_id, lock=True)
        record(s, ctx, "report.deleted", "report", row.id, client_id=row.client_id, title=row.title)
        s.delete(row)


def page(ctx: Context, report_id: uuid.UUID) -> Page:
    with ctx.session() as s:
        return _page(s, _load(s, ctx, report_id))


def _page(s: TenantSession, row: Report) -> Page:
    brand = s.get(Brand, row.brand_id) if row.brand_id else None
    org = s.scalars(select(Organization)).one()
    colors = (brand.kit.get("colors") or {}) if brand else {}
    client = s.scalar(select(Client.name).where(Client.id == row.client_id))
    campaign = s.scalar(select(Campaign.name).where(Campaign.id == row.campaign_id)) if row.campaign_id else None
    return Page(row, org.name, org.logo_key, client, brand.logo_key if brand else None, colors.get("highlight") or COLOR, campaign,
                row.data.get("posts") or [])


def finished(p: Page) -> Page:
    if p.report.status != "ready":
        raise ApiError(409, "wrong_state", "The numbers are still being collected.")
    return p


def total(posts: list[dict], what: str) -> tuple[int | None, int]:
    """(the sum, of how many posts). None when no platform gave this number."""
    known = [p[what] for p in posts if p[what] is not None]
    return (sum(known) if known or not posts else None), len(known)


# ---------------------------------------------------------------- collecting the numbers
def _posts(row: Report):
    zone = ZoneInfo(row.timezone)
    start, end = (datetime.combine(d, time(), zone) for d in (row.first_day, row.last_day + timedelta(days=1)))
    q = (select(Post, SocialAccount).join(SocialAccount, SocialAccount.id == Post.social_account_id)
         .where(Post.client_id == row.client_id, Post.status == "published", Post.published_at >= start, Post.published_at < end)
         .order_by(Post.published_at, Post.id))
    if row.platform:
        q = q.where(SocialAccount.platform == row.platform)
    if row.campaign_id:
        q = q.where(Post.clip_id.in_(select(Clip.id).join(ContentProject, ContentProject.id == Clip.project_id)
                                     .where(ContentProject.campaign_id == row.campaign_id)))
    return q


def fill_due() -> int:
    """One round of the courier."""
    done = 0
    for org_id in workspaces_from("system_orgs_with_reports_to_fill"):
        while claimed := _claim(org_id):
            try:
                _fill(org_id, *claimed)
                done += 1
            except Exception:  # a mistake of ours must not stop the reports of others
                log.exception("report %s", claimed[0])
    return done


def _claim(org_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID, bool] | None:
    """(report, claim, whether this is the last try)"""
    with tenant_session(org_id) as s:
        row = s.scalar(select(Report).where(Report.status == "collecting", Report.next_try_at <= _now())
                       .order_by(Report.next_try_at).limit(1).with_for_update(skip_locked=True))
        if row is None:
            return None
        row.claim, row.next_try_at, row.tries = uuid.uuid4(), _now() + LEASE, row.tries + 1
        return row.id, row.claim, row.tries >= TRIES


def _fill(org_id: uuid.UUID, report_id: uuid.UUID, claim: uuid.UUID, last: bool) -> None:
    mine = (Report.id == report_id, Report.claim == claim, Report.status == "collecting")
    with tenant_session(org_id) as s:
        row = s.scalar(select(Report).where(*mine))
        if row is None:
            return
        rows = [tuple(r) for r in s.execute(_posts(row))]
    said: dict[Post, numbers.Said] = {}
    unanswered: set[Post] = set()  # the platform was down: the regular round asks again
    for account_id in dict.fromkeys(a.id for _, a in rows):
        some = [p for p, a in rows if a.id == account_id]
        platform = next(a.platform for _, a in rows if a.id == account_id)
        with tenant_session(org_id) as s:  # a long report keeps its claim
            if not s.execute(update(Report).where(*mine).values(next_try_at=_now() + LEASE)).rowcount:
                return
        try:
            said |= numbers.read(platform, some, social.tokens(org_id, account_id)[1])
        except base.NeedsReconnect:
            said |= {p: f"The {LABEL[platform]} account is not connected any more." for p in some}
        except base.PlatformError as e:
            if not last:
                with tenant_session(org_id) as s:
                    s.execute(update(Report).where(*mine).values(next_try_at=_now() + AGAIN))
                return
            said |= {p: str(e) for p in some}
            unanswered |= set(some)
    at = _now()
    with tenant_session(org_id) as s:
        row = s.scalar(select(Report).where(*mine).with_for_update())
        if row is None:
            return
        for platform in dict.fromkeys(a.platform for _, a in rows):
            keep(s, {p: said[p] for p, a in rows if a.platform == platform and p not in unanswered}, platform, at)
        row.data = {"posts": [_line(p, a, said[p]) for p, a in rows]}
        row.status, row.captured_at, row.claim = "ready", at, None
        if row.schedule_id:
            from app.modules.reports import schedules  # it needs this module too
            schedules.ready(s, row)


def _line(p: Post, a: SocialAccount, n: numbers.Said) -> dict:
    return {"id": str(p.id), "title": p.title or "Clip", "platform": a.platform, "account": a.display_name,
            "published_at": p.published_at.isoformat(), "link": p.permalink, "missing": n if isinstance(n, str) else None,
            **asdict(Numbers() if isinstance(n, str) else n)}


# ---------------------------------------------------------------- sending it
def new_token(org_id: uuid.UUID) -> tuple[str, bytes]:
    """(what the link has, what is stored). The workspace is a part, because the link can only be read from inside it."""
    token = f"{org_id.hex}.{secrets.token_urlsafe(32)}"
    return token, _hash(token)


def address(token: str) -> str:
    return f"{get_settings().public_url.rstrip('/')}/report#token={token}"


def letter(agency: str, title: str, name: str, email: str, message: str | None, url: str, days: int) -> Mail:
    words = f"{message}\n\n" if message else ""
    return Mail(
        email, f"{agency}: {title}",
        f"Hello {name},\n\n{words}{agency} has a report for you, “{title}”:\n\n{url}\n\n"
        f"The link works for {days} {'day' if days == 1 else 'days'}. You don't need an account, and you can save the report as "
        "a PDF there.\n")


def send(ctx: Context, report_id: uuid.UUID, name: str, email: str, message: str | None, days: int) -> tuple[ReportLink, str, Mail]:
    require_mail()
    rate_limit.hit("report-link", str(ctx.org_id), 300, DAY)
    rate_limit.hit("approval-link-to", f"{ctx.org_id} {email}", 30, DAY)
    token, hashed = new_token(ctx.org_id)
    with ctx.session() as s:
        row = _load(s, ctx, report_id, lock=True)
        if row.status != "ready":
            raise ApiError(409, "wrong_state", "The numbers are still being collected.")
        link = ReportLink(client_id=row.client_id, report_id=row.id, token_hash=hashed, name=name, email=email,
                          expires_at=_now() + timedelta(days=days), created_by=ctx.user_id)
        s.add(link)
        row.sent_at = row.sent_at or _now()
        s.flush()
        record(s, ctx, "report.sent", "report", row.id, client_id=row.client_id, title=row.title, to=email)
        agency, title = s.scalars(select(Organization.name)).one(), row.title
    url = address(token)
    return link, url, letter(agency, title, name, email, message, url, days)


def links(ctx: Context, report_id: uuid.UUID) -> list[ReportLink]:
    with ctx.session() as s:
        _load(s, ctx, report_id)
        return list(s.scalars(select(ReportLink).where(ReportLink.report_id == report_id).order_by(ReportLink.created_at.desc()).limit(100)))


def revoke(ctx: Context, link_id: uuid.UUID) -> None:
    with ctx.session() as s:
        link = s.scalar(select(ReportLink).where(ReportLink.id == link_id, ReportLink.client_id.in_(clients.visible_ids(ctx)))
                        .with_for_update())
        if link is None:
            raise ApiError(404, "not_found", "This link was not found.")
        if link.revoked_at is None:
            link.revoked_at = _now()
            record(s, ctx, "report_link.revoked", "report_link", link.id, client_id=link.client_id, email=link.email)


def with_link(token: str, ip: str | None) -> Page:
    """The same answer for a link that is unknown, revoked or expired, or whose workspace is gone."""
    try:
        org_id = uuid.UUID(hex=token.partition(".")[0])
    except ValueError:
        org_id = None
    if org_id:
        with tenant_session(org_id) as s:
            link = s.scalar(select(ReportLink).join(Organization, Organization.id == ReportLink.org_id).where(
                ReportLink.token_hash == _hash(token), ReportLink.revoked_at.is_(None), ReportLink.expires_at > _now(),
                Organization.deleted_at.is_(None)))
            if link:
                link.opened_at = link.opened_at or _now()
                return _page(s, s.get(Report, link.report_id))
    rate_limit.hit("portal-ip", rate_limit.network(ip), 20, 60)
    raise ApiError(404, "link_closed", "This link doesn't work any more. Please ask for a new one.")


# ---------------------------------------------------------------- CSV
def _safe(v: Any) -> Any:
    """Excel runs a cell that begins like this as a formula, and titles are written by people."""
    return f"'{v}" if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def as_csv(p: Page) -> bytes:
    zone, out = ZoneInfo(p.report.timezone), io.StringIO()
    w = csv.writer(out)
    w.writerow(["Title", "Platform", "Account", f"Posted ({p.report.timezone})", "Views", "Likes", "Comments", "Shares", "Saves",
                "Average seconds watched", "Average percent watched", "Link", "Why numbers are missing"])
    for x in p.posts:
        w.writerow([_safe(x["title"]), LABEL[x["platform"]], _safe(x["account"]),
                    datetime.fromisoformat(x["published_at"]).astimezone(zone).strftime("%Y-%m-%d %H:%M"),
                    *("" if x.get(k) is None else x[k] for k in (*COUNTS, "avg_watch_s", "avg_view_pct")), x["link"] or "", x["missing"] or ""])
    return "\ufeff".encode() + out.getvalue().encode()  # the mark tells Excel that it is UTF-8
