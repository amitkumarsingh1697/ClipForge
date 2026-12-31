from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.core.context import Context
from app.modules.analytics import learn, service
from app.modules.workspaces.deps import require

router = APIRouter(prefix="/orgs/{org_id}/analytics", tags=["analytics"])
See = Annotated[Context, Depends(require("analytics.view"))]
Platform = Literal["youtube", "instagram", "facebook", "tiktok"]
Days = Annotated[int, Query(ge=1, le=service.MOST_DAYS)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class WorkCounts(BaseModel):
    clips_made: int
    published: int
    failed: int
    unclear: int  # somebody has to look whether these are posted
    scheduled: int
    waiting: int  # for a decision, by the agency or the client
    active_campaigns: int


class ClientWork(WorkCounts):
    id: uuid.UUID
    name: str
    last_post_at: datetime | None


class PlatformWork(BaseModel):
    platform: Platform
    published: int
    failed: int


class Overview(WorkCounts):
    """`clips_made`, `published` and `failed` are since `first_day`. The others are as of now."""
    first_day: date
    timezone: str
    clients: int
    platforms: list[PlatformWork]
    by_client: list[ClientWork]


class Known(Out):
    value: float | None  # null: the platform did not give it. That is not zero
    known: int  # from how many posts


class ResultGroup(Out):
    name: str
    posts: int
    views: Known
    average: float | None  # views of one post


class ResultGroups(BaseModel):
    campaign: list[ResultGroup]
    hook: list[ResultGroup]
    length: list[ResultGroup]
    captions: list[ResultGroup]
    goal: list[ResultGroup]


class ViewsOnDay(BaseModel):
    day: date
    views: int


class PlatformResults(BaseModel):
    platform: Platform
    posts: int
    views: Known
    likes: Known
    comments: Known
    shares: Known
    saves: Known
    avg_watch_s: Known
    avg_view_pct: Known
    engagement: Known | None  # percent. null: this platform's rules don't let tools calculate it
    views_by_day: list[ViewsOnDay]  # all views so far, at the end of each day
    groups: ResultGroups


class PostResult(BaseModel):
    """A number is null when the platform did not give it. `missing` says why the last question gave none."""
    id: uuid.UUID
    clip_id: uuid.UUID | None
    title: str
    platform: Platform
    account: str
    campaign: str | None
    published_at: datetime
    link: str | None
    captured_at: datetime | None
    missing: str | None
    views: int | None
    likes: int | None
    comments: int | None
    shares: int | None
    saves: int | None
    avg_watch_s: float | None
    avg_view_pct: float | None


class ClientResults(BaseModel):
    first_day: date
    timezone: str
    as_of: datetime | None  # when the newest number was given
    platforms: list[PlatformResults]
    posts: list[PostResult]  # the newest 500
    posts_total: int


class Reading(Out):
    captured_at: datetime
    views: int | None
    likes: int | None
    comments: int | None
    shares: int | None
    saves: int | None
    avg_watch_s: float | None
    avg_view_pct: float | None


class PostHistory(PostResult):
    next_at: datetime | None  # when the platform is asked again
    history: list[Reading]


class Finding(BaseModel):
    """Clips of one kind next to all others of this client on this platform. It does not prove a cause."""
    factor: Literal["hook", "length", "captions", "goal", "format", "time", "day"]
    value: str
    more: bool
    clips: int
    others: int
    ratio: float  # typical views of these clips, for one view of the others
    low: float    # with 95% certainty, the ratio is between these two
    high: float
    chance: float
    confidence: Literal["high", "medium"]


class PlatformInsights(BaseModel):
    platform: Platform
    status: Literal["few_clips", "few_views", "ready", "not_allowed"]
    clips: int  # with numbers from about a week after they went out
    findings: list[Finding]


class ClientInsights(BaseModel):
    learned_at: datetime | None
    clips_needed: int
    hook_used: str | None  # most new clips get this kind of hook
    platforms: list[PlatformInsights]


class ClientFinding(BaseModel):
    client_id: uuid.UUID
    client: str
    platform: Platform
    finding: Finding


class Insights(BaseModel):
    items: list[ClientFinding]


class PaidPost(BaseModel):
    id: uuid.UUID
    title: str
    platform: Platform
    account: str
    published_at: datetime
    link: str | None  # to hand in where the campaign is
    visibility: str | None
    views: int | None
    estimate_minor: int | None  # empty: no rate, no views yet, or YouTube, whose rules forbid it


class Earnings(BaseModel):
    """An estimate. What is really paid is decided where the links are handed in."""
    currency: str
    posts: list[PaidPost]  # the newest 500
    posts_total: int
    estimated: int         # so many of them have an estimate
    estimate_minor: int | None


NUMBERS = ("captured_at", "missing", "views", "likes", "comments", "shares", "saves", "avg_watch_s", "avg_view_pct")


def _post(x: service.Line) -> dict:
    return {"id": x.post.id, "clip_id": x.post.clip_id, "title": x.post.title or "Clip", "platform": x.platform, "account": x.account,
            "campaign": x.campaign, "published_at": x.post.published_at, "link": x.post.permalink,
            **{k: getattr(x.numbers, k, None) for k in NUMBERS}}


@router.get("/overview")
def get_overview(ctx: See, days: Days = 30) -> Overview:
    return Overview(**service.overview(ctx, days))


@router.get("/campaigns/{campaign_id}/earnings")
def get_campaign_earnings(campaign_id: uuid.UUID, ctx: See) -> Earnings:
    """For the agency's own people."""
    campaign, found = service.earnings(ctx, campaign_id)
    known = [worth for _, worth in found if worth is not None]
    return Earnings(
        currency=(campaign.pay or {}).get("currency") or "USD", posts_total=len(found), estimated=len(known), estimate_minor=sum(known) if known else None,
        posts=[PaidPost(id=x.post.id, title=x.post.title or "Clip", platform=x.platform, account=x.account, published_at=x.post.published_at,
                        link=x.post.permalink, visibility=x.post.visibility, views=x.numbers and x.numbers.views, estimate_minor=worth)
               for x, worth in found[:service.MOST_POSTS]])


@router.get("/clients/{client_id}")
def get_client_results(client_id: uuid.UUID, ctx: See, days: Days = 90, campaign_id: uuid.UUID | None = None) -> ClientResults:
    """Posts that went out in the last days (today is one of them, in the client's time zone), and how they are doing now."""
    r = service.results(ctx, client_id, days, campaign_id)
    return ClientResults(
        first_day=r.first_day, timezone=r.timezone, as_of=r.as_of, posts_total=len(r.lines), posts=[_post(x) for x in r.lines[:service.MOST_POSTS]],
        platforms=[PlatformResults(
            platform=p.platform, posts=p.posts, **{k: Known.model_validate(v) for k, v in p.sums.items()},
            avg_watch_s=Known.model_validate(p.avg_watch_s), avg_view_pct=Known.model_validate(p.avg_view_pct),
            engagement=p.engagement and Known.model_validate(p.engagement),
            views_by_day=[ViewsOnDay(day=d, views=v) for d, v in p.views_by_day],
            groups=ResultGroups(**{k: [ResultGroup.model_validate(g) for g in v] for k, v in p.groups.items()})) for p in r.platforms])


@router.get("/clients/{client_id}/insights")
def get_client_insights(client_id: uuid.UUID, ctx: See) -> ClientInsights:
    """What works for this client, learned from their own posts only. For the agency's own people."""
    model, at = learn.insights(ctx, client_id)
    return ClientInsights(learned_at=at, clips_needed=learn.MIN_CLIPS, hook_used=learn.hook_style(model), platforms=model["platforms"])


@router.get("/insights")
def list_insights(ctx: See, limit: Annotated[int, Query(ge=1, le=20)] = 4) -> Insights:
    """The surest finding of each client, in the order of their names."""
    return Insights(items=learn.newest(ctx, limit))


@router.get("/posts/{post_id}")
def get_post_results(post_id: uuid.UUID, ctx: See) -> PostHistory:
    line, history = service.one(ctx, post_id)
    return PostHistory(**_post(line), next_at=line.numbers and line.numbers.next_at, history=[Reading.model_validate(h) for h in history])
