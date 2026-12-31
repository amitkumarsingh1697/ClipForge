from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import AnyHttpUrl, BaseModel, Field

from app.config import get_settings
from app.core import storage
from app.core.context import Context
from app.core.errors import ApiError
from app.modules.posts import service
from app.modules.social.routes import Platform
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input

router = APIRouter(prefix="/orgs/{org_id}", tags=["posts"])
See = Annotated[Context, Depends(require("sources.create", "review.internal", "posts.schedule"))]
Plan = Annotated[Context, Depends(require("posts.schedule"))]
Publish = Annotated[Context, Depends(require("posts.publish"))]
PostStatus = Literal["scheduled", "publishing", "published", "failed", "needs_check", "cancelled"]
Visibility = Literal["public", "unlisted", "private", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR",
                     "SELF_ONLY"]
MOST = 1000


class PostTo(Input):
    """One account, and the settings its platform has. The others are ignored."""
    account_id: uuid.UUID
    visibility: Visibility | None = None  # YouTube, TikTok
    made_for_kids: bool = False           # YouTube
    comments: bool = False                # TikTok, and all below
    duet: bool = False
    stitch: bool = False
    own_brand: bool = False
    paid_partnership: bool = False


class NewPosts(Input):
    clip_id: uuid.UUID
    version: Annotated[int, Field(ge=1)]  # the one this person looked at; it must be the newest, and approved
    publish_at: datetime | None = None    # empty: now
    accounts: Annotated[list[PostTo], Field(min_length=1, max_length=50)]


class NewTime(Input):
    publish_at: datetime


class Again(Input):
    publish_at: datetime | None = None  # empty: now


class Looked(Input):
    posted: bool
    link: AnyHttpUrl | None = None


class PostOut(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    clip_id: uuid.UUID | None  # empty when the clip was deleted
    campaign_id: uuid.UUID | None
    title: str | None
    cover_url: str | None
    account_id: uuid.UUID
    account: str
    platform: Platform
    status: PostStatus
    at: datetime  # when it was published, or will be
    problem: str | None  # what will stop a planned post
    error: str | None    # why it failed, or why it is tried again
    link: str | None
    visibility: str | None  # as the platform says


class PostList(BaseModel):
    items: list[PostOut]
    more: bool        # there are more than fit into one answer
    test_mode: bool   # stand-ins on this computer are used, and nothing reaches a real platform


class PostingChoices(BaseModel):
    """What TikTok allows this account right now. Empty for the other platforms."""
    visibility: list[Visibility]
    comments: bool
    duet: bool
    stitch: bool
    longest_s: int | None


def _out(row: service.Row) -> PostOut:
    post, account, clip, version, campaign_id = row
    return PostOut(
        id=post.id, client_id=post.client_id, clip_id=post.clip_id, campaign_id=campaign_id, title=post.title,
        cover_url=storage.cover_link(version.cover_key) if version and version.cover_key else None,
        account_id=account.id, account=account.display_name, platform=account.platform, status=post.status,
        at=post.published_at or post.publish_at, problem=service.problem(row), error=post.last_error, link=post.permalink,
        visibility=post.visibility)


@router.get("/posts")
def list_posts(ctx: See, start: datetime | None = None, end: datetime | None = None, clip_id: uuid.UUID | None = None,
               client_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None, platform: Platform | None = None,
               status: PostStatus | None = None) -> PostList:
    """By time. Cancelled ones only when asked for."""
    if start and end and end - start > timedelta(days=70):
        raise ApiError(422, "invalid", "At most 70 days at once.")
    rows = service.listing(ctx, start, end, clip_id, status, client_id, platform, campaign_id, MOST + 1)
    return PostList(items=[_out(r) for r in rows[:MOST]], more=len(rows) > MOST, test_mode=bool(get_settings().platforms_test_url))


@router.post("/posts", status_code=201)
def plan_posts(body: NewPosts, ctx: Plan) -> PostList:
    """The approved version of a clip, for some accounts of its client. All of them or none."""
    service.plan(ctx, body.clip_id, body.version, body.publish_at,
                 {a.account_id: a.model_dump(exclude={"account_id"}) for a in body.accounts})
    return list_posts(ctx, clip_id=body.clip_id)


@router.patch("/posts/{post_id}", status_code=204)
def move_post(post_id: uuid.UUID, body: NewTime, ctx: Plan) -> None:
    service.move(ctx, post_id, body.publish_at)


@router.post("/posts/{post_id}/cancel", status_code=204)
def cancel_post(post_id: uuid.UUID, ctx: Plan) -> None:
    service.cancel(ctx, post_id)


@router.post("/posts/{post_id}/retry", status_code=204)
def retry_post(post_id: uuid.UUID, body: Again, ctx: Plan) -> None:
    """One that failed. It goes out with the version that is approved now."""
    service.retry(ctx, post_id, body.publish_at)


@router.post("/posts/{post_id}/resolve", status_code=204)
def resolve_post(post_id: uuid.UUID, body: Looked, ctx: Publish) -> None:
    """Somebody looked at the account and says whether the post is there."""
    service.resolve(ctx, post_id, body.posted, str(body.link) if body.link else None)


@router.post("/posts/{post_id}/public", status_code=204)
def make_post_public(post_id: uuid.UUID, ctx: Publish) -> None:
    """A YouTube video that only some people can see so far."""
    service.make_public(ctx, post_id)


@router.get("/social-accounts/{account_id}/posting")
def posting_choices(account_id: uuid.UUID, ctx: Plan) -> PostingChoices:
    d = service.choices(ctx, account_id)
    return PostingChoices(
        visibility=[v for v in d.get("privacy_level_options", []) if v in service.rules.TIKTOK_VISIBILITY],
        comments=bool(d) and not d.get("comment_disabled"), duet=bool(d) and not d.get("duet_disabled"),
        stitch=bool(d) and not d.get("stitch_disabled"), longest_s=d.get("max_video_post_duration_sec"))
