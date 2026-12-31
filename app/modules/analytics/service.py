"""How posts are doing: for the agency's work, for a client or one of their campaigns, and for one post.

YouTube's rules shape this (developers.google.com/youtube/terms/developer-policies-guide): its numbers are never added
to those of another platform, nothing but sums and simple averages is calculated from them, and channels of different
clients are not compared. So views always stand per platform, and the agency's overview counts work, not views.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Date, cast, func, select

from app.config import get_settings
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.analytics.models import PostNumbers
from app.modules.campaigns import service as campaigns
from app.modules.campaigns.models import Campaign
from app.modules.clients import service as clients
from app.modules.clients.models import Client
from app.modules.content.models import Clip, ContentProject
from app.modules.posts.models import Post
from app.modules.reports.models import Snapshot
from app.modules.reports.numbers import COUNTS, LABEL
from app.modules.social.models import SocialAccount
from app.modules.workspaces.models import Organization

MOST_DAYS, MOST_POSTS = 366, 500
LENGTHS = ((20, "Under 20 s"), (35, "20 to 35 s"), (60, "35 to 60 s"), (float("inf"), "60 s or more"))


@dataclass
class Line:
    post: Post
    platform: str
    account: str
    campaign: str | None
    numbers: PostNumbers | None


@dataclass
class Sum:
    value: float | None  # None: no platform gave it
    known: int           # from how many posts


@dataclass
class Group:
    name: str
    posts: int
    views: Sum
    average: float | None  # views of one post


@dataclass
class PlatformResults:
    platform: str
    posts: int
    sums: dict[str, Sum]
    avg_watch_s: Sum
    avg_view_pct: Sum
    engagement: Sum | None  # None: this platform does not allow tools to calculate it
    views_by_day: list[tuple[date, int]]
    groups: dict[str, list[Group]]


@dataclass
class Results:
    first_day: date
    timezone: str
    as_of: datetime | None
    lines: list[Line]
    platforms: list[PlatformResults] = field(default_factory=list)


def _sum(values: list[float | None]) -> Sum:
    known = [v for v in values if v is not None]
    return Sum(sum(known) if known else None, len(known))


def _mean(values: list[float | None]) -> Sum:
    known = [v for v in values if v is not None]
    return Sum(sum(known) / len(known) if known else None, len(known))


def _engagement(lines: list[Line]) -> Sum:
    """Likes, comments and shares for each view, in percent, over the posts where all four are known."""
    full = [n for x in lines if (n := x.numbers) and None not in (n.views, n.likes, n.comments, n.shares)]
    views = sum(n.views for n in full)
    return Sum(100 * sum(n.likes + n.comments + n.shares for n in full) / views if views else None, len(full) if views else 0)


def length_of(traits: dict) -> str | None:
    seconds = traits.get("seconds")
    return None if seconds is None else next(name for below, name in LENGTHS if seconds < below)


def hook_of(traits: dict) -> str | None:
    if "hook" not in traits:
        return None
    return traits.get("hook_style") or "own" if traits["hook"] else "none"


BY: dict[str, Callable[[Line], str | None]] = {
    "campaign": lambda x: x.campaign, "hook": lambda x: hook_of(x.post.traits), "length": lambda x: length_of(x.post.traits),
    "captions": lambda x: x.post.traits.get("captions"), "goal": lambda x: x.post.traits.get("goal")}


def _groups(lines: list[Line]) -> dict[str, list[Group]]:
    out = {}
    for what, of in BY.items():
        sorted_: dict[str, list[Line]] = {}
        for x in lines:
            if name := of(x):
                sorted_.setdefault(name, []).append(x)
        some = []
        for name, xs in sorted_.items():
            views = _sum([x.numbers and x.numbers.views for x in xs])
            some.append(Group(name, len(xs), views, views.value / views.known if views.known else None))
        out[what] = sorted(some, key=lambda g: (-(g.average or 0), g.name))
    return out


def _lines(s: TenantSession, *where) -> list[Line]:
    return [Line(*r) for r in s.execute(
        select(Post, SocialAccount.platform, SocialAccount.display_name, Campaign.name, PostNumbers)
        .join(SocialAccount, SocialAccount.id == Post.social_account_id)
        .outerjoin(PostNumbers, PostNumbers.post_id == Post.id).outerjoin(Clip, Clip.id == Post.clip_id)
        .outerjoin(ContentProject, ContentProject.id == Clip.project_id).outerjoin(Campaign, Campaign.id == ContentProject.campaign_id)
        .where(Post.status == "published", *where).order_by(Post.published_at.desc(), Post.id))]


def _by_day(s: TenantSession, posts: list[uuid.UUID], first: date, last: date, zone: str) -> dict[uuid.UUID, dict[date, int]]:
    """The last views that each post had on each day when it was asked for."""
    day = cast(func.timezone(zone, Snapshot.captured_at), Date)
    out: dict[uuid.UUID, dict[date, int]] = {}
    for post, d, views in s.execute(
            select(Snapshot.post_id, day, Snapshot.views).distinct(Snapshot.post_id, day)
            .where(Snapshot.post_id.in_(posts), Snapshot.views.is_not(None), day >= first, day <= last)
            .order_by(Snapshot.post_id, day, Snapshot.captured_at.desc())):
        out.setdefault(post, {})[d] = views
    return out


def _curve(found: list[dict[date, int]], last: date) -> list[tuple[date, int]]:
    """Views of all these posts together at the end of each day. A post keeps its last number until it is asked again."""
    if not (days := [d for x in found for d in x]):
        return []
    out, now, d = [], [0] * len(found), min(days)
    while d <= last:
        now = [x.get(d, was) for x, was in zip(found, now, strict=True)]
        out.append((d, sum(now)))
        d += timedelta(days=1)
    return out


def results(ctx: Context, client_id: uuid.UUID, days: int, campaign_id: uuid.UUID | None) -> Results:
    """Posts that went out in the last days, as they are doing now."""
    with ctx.session() as s:
        client = clients.load(s, ctx, client_id)
        zone = client.timezone or s.scalar(select(Organization.timezone))
        today = datetime.now(ZoneInfo(zone)).date()
        first = today - timedelta(days=days - 1)
        where = [Post.client_id == client_id, Post.published_at >= datetime.combine(first, time(), ZoneInfo(zone))]
        if campaign_id:
            if campaigns.load(s, ctx, campaign_id).client_id != client_id:
                raise ApiError(404, "not_found", "This client has no such campaign.")
            where.append(ContentProject.campaign_id == campaign_id)
        lines = _lines(s, *where)
        curves = _by_day(s, [x.post.id for x in lines], first, today, zone)
    out = Results(first, zone, max((x.numbers.captured_at for x in lines if x.numbers and x.numbers.captured_at), default=None), lines)
    for platform in LABEL:
        if not (some := [x for x in lines if x.platform == platform]):
            continue
        def values(what: str, some: list[Line] = some) -> list[float | None]:
            return [x.numbers and getattr(x.numbers, what) for x in some]
        out.platforms.append(PlatformResults(
            platform, len(some), {k: _sum(values(k)) for k in COUNTS}, _mean(values("avg_watch_s")), _mean(values("avg_view_pct")),
            None if platform == "youtube" else _engagement(some),
            _curve([curves[x.post.id] for x in some if x.post.id in curves], today), _groups(some)))
    return out


def earnings(ctx: Context, campaign_id: uuid.UUID) -> tuple[Campaign, list[tuple[Line, int | None]]]:
    """The posts of a campaign that is paid per view, each with what its views so far would bring. YouTube allows no
    sums of money out of its numbers without asking, so its posts have none until the operator says that it does."""
    if ctx.is_external:
        raise ApiError(403, "forbidden", "Your role doesn't allow this.")
    allowed = get_settings().youtube_insights
    with ctx.session() as s:
        row = campaigns.load(s, ctx, campaign_id)
        rate = (row.pay or {}).get("rate_minor")

        def worth(x: Line) -> int | None:
            views = x.numbers and x.numbers.views
            return None if rate is None or views is None or (x.platform == "youtube" and not allowed) else round(views * rate / 1000)
        return row, [(x, worth(x)) for x in _lines(s, Campaign.id == campaign_id)]


def one(ctx: Context, post_id: uuid.UUID) -> tuple[Line, list[Snapshot]]:
    """A post with everything its platform ever said about it."""
    with ctx.session() as s:
        found = _lines(s, Post.id == post_id, Post.client_id.in_(clients.visible_ids(ctx)))
        if not found:
            raise ApiError(404, "not_found", "This post was not found, or it is not published yet.")
        return found[0], list(s.scalars(select(Snapshot).where(Snapshot.post_id == post_id).order_by(Snapshot.captured_at)))


def overview(ctx: Context, days: int) -> dict:
    """The agency's work in the last days. Only for its own people: it is about all of their clients."""
    if ctx.is_external:
        raise ApiError(403, "forbidden", "Your role doesn't allow this.")
    mine = clients.visible_ids(ctx)
    with ctx.session() as s:
        zone = s.scalar(select(Organization.timezone))
        first = datetime.now(ZoneInfo(zone)).date() - timedelta(days=days - 1)
        start = datetime.combine(first, time(), ZoneInfo(zone))
        open_ = select(Client.id).where(Client.id.in_(mine), Client.status != "archived")

        def by_client(column, *where) -> dict[uuid.UUID, int]:
            return dict(s.execute(select(column, func.count()).where(column.in_(open_), *where).group_by(column)).all())
        published = by_client(Post.client_id, Post.status == "published", Post.published_at >= start)
        # A failed post has no time of its own. It counts on the day it was planned for
        failed = by_client(Post.client_id, Post.status == "failed", Post.publish_at >= start)
        unclear = by_client(Post.client_id, Post.status == "needs_check")
        scheduled = by_client(Post.client_id, Post.status.in_(("scheduled", "publishing")))
        made = by_client(Clip.client_id, Clip.render_status == "ready", Clip.created_at >= start)
        waiting = by_client(Clip.client_id, Clip.review_status.in_(("internal_review", "client_review")))
        running = by_client(Campaign.client_id, Campaign.status == "active")
        last = dict(s.execute(select(Post.client_id, func.max(Post.published_at)).where(Post.client_id.in_(open_)).group_by(Post.client_id)).all())
        names = s.execute(select(Client.id, Client.name).where(Client.id.in_(open_)).order_by(func.lower(Client.name), Client.id)).all()
        by_platform = {p: (n, bad) for p, n, bad in s.execute(
            select(SocialAccount.platform, func.count().filter(Post.status == "published"), func.count().filter(Post.status == "failed"))
            .join(Post, Post.social_account_id == SocialAccount.id).where(
                Post.client_id.in_(open_), (Post.status == "published") & (Post.published_at >= start)
                | (Post.status == "failed") & (Post.publish_at >= start)).group_by(SocialAccount.platform))}
    counts = {"clips_made": made, "published": published, "failed": failed, "unclear": unclear, "scheduled": scheduled,
              "waiting": waiting, "active_campaigns": running}
    return {"first_day": first, "timezone": zone, "clients": len(names), **{k: sum(v.values()) for k, v in counts.items()},
            "platforms": [{"platform": p, "published": by_platform[p][0], "failed": by_platform[p][1]} for p in LABEL if p in by_platform],
            "by_client": [{"id": i, "name": name, "last_post_at": last.get(i), **{k: v.get(i, 0) for k, v in counts.items()}} for i, name in names]}
