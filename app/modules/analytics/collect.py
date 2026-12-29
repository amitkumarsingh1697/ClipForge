"""Asks the platforms again and again how posts are doing, and keeps every answer.

Often while a post is new, seldom later. YouTube lets a tool keep numbers only as long as it goes on making sure that
the video and the permission still exist, at least every 30 days (developers.google.com/youtube/terms/developer-policies,
III.E.4). So its older videos are asked about for ever, and numbers that could not be confirmed are deleted.
"""
from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update

from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.analytics.models import PostNumbers
from app.modules.posts.models import Post
from app.modules.reports import numbers
from app.modules.reports.models import Snapshot
from app.modules.reports.numbers import LABEL, Numbers
from app.modules.social import service as social
from app.modules.social.models import SocialAccount
from app.modules.social.platforms import base

log = logging.getLogger(__name__)
LEASE, DOWN = timedelta(minutes=10), timedelta(hours=1)
AT_ONCE = 50  # posts of one account in one go
EVERY = ((timedelta(days=2), timedelta(hours=6)), (timedelta(days=15), timedelta(days=1)),  # (younger than, how often)
         (timedelta(days=90), timedelta(days=7)))
LATER, UNTIL = timedelta(days=14), timedelta(days=730)  # Instagram keeps its numbers for two years
CONFIRM_DAYS = 30
FIELDS = tuple(asdict(Numbers()))


def _now() -> datetime:
    return datetime.now(UTC)


def _next(post: Post, platform: str, now: datetime) -> datetime | None:
    if not post.external_id and platform != "tiktok":  # a person said that it is there, and nobody knows its number
        return None
    age = now - post.published_at
    if age > UNTIL and platform != "youtube":
        return None
    return now + next((often for younger, often in EVERY if age < younger), LATER)


def keep(s: TenantSession, said: dict[Post, numbers.Said], platform: str, at: datetime) -> None:
    """Stores what a platform said about some posts of one account. In the caller's transaction."""
    # In a fixed order, so that a report and the regular round can't wait for each other
    rows = {r.post_id: r for r in s.scalars(select(PostNumbers).where(PostNumbers.post_id.in_([p.id for p in said]))
                                            .order_by(PostNumbers.post_id).with_for_update())}
    for post, answer in said.items():
        row = rows.get(post.id)
        if row is None:  # deleted in the meantime
            continue
        row.asked_at, row.next_at = at, _next(post, platform, at)
        if isinstance(answer, str):
            row.missing = answer[:500]
            continue
        row.missing, row.captured_at = None, at
        for k, v in asdict(answer).items():
            setattr(row, k, v)
        s.add(Snapshot(org_id=s.org_id, post_id=post.id, captured_at=at, **asdict(answer)))
        if post.external_id:  # TikTok tells it only now
            s.execute(update(Post).where(Post.id == post.id, Post.external_id.is_(None)).values(external_id=post.external_id))


def ask_due(stopping: threading.Event | None = None) -> int:
    """One round of the courier. Several can do this at the same time."""
    done = 0
    for org_id in workspaces_from("system_orgs_with_numbers_to_ask"):
        while not (stopping and stopping.is_set()) and (claimed := _claim(org_id)):
            try:
                _ask(org_id, *claimed)
                done += 1
            except Exception:  # a mistake of ours must not stop the others. It is tried again when the lease ends
                log.exception("numbers of account %s", claimed[0])
    return done


def _claim(org_id: uuid.UUID) -> tuple[uuid.UUID, list[Post]] | None:
    """Some posts of one account."""
    due = PostNumbers.next_at <= _now()
    with tenant_session(org_id) as s:
        account = s.scalar(select(PostNumbers.social_account_id).where(due).order_by(PostNumbers.next_at).limit(1)
                           .with_for_update(skip_locked=True))
        if account is None:
            return None
        rows = list(s.scalars(select(PostNumbers).where(due, PostNumbers.social_account_id == account)
                              .order_by(PostNumbers.post_id).limit(AT_ONCE).with_for_update(skip_locked=True)))
        for r in rows:
            r.next_at = _now() + LEASE
        return account, list(s.scalars(select(Post).where(Post.id.in_([r.post_id for r in rows]))))


def _ask(org_id: uuid.UUID, account_id: uuid.UUID, posts: list[Post]) -> None:
    with tenant_session(org_id) as s:
        platform = s.scalar(select(SocialAccount.platform).where(SocialAccount.id == account_id))
    said: dict[Post, numbers.Said]
    try:
        said = numbers.read(platform, posts, social.tokens(org_id, account_id)[1])
    except base.NeedsReconnect:
        said = dict.fromkeys(posts, f"The {LABEL[platform]} account is not connected any more.")
    except base.PlatformError as e:  # says nothing about the posts
        log.warning("no numbers from account %s: %s", account_id, e)
        with tenant_session(org_id) as s:
            s.execute(update(PostNumbers).where(PostNumbers.post_id.in_([p.id for p in posts])).values(next_at=_now() + DOWN))
        return
    with tenant_session(org_id) as s:
        keep(s, said, platform, _now())


def forget_unconfirmed() -> None:
    """YouTube's rule, see above. Reports that were made stay as they are: they say of which day their numbers are."""
    for org_id in workspaces_from("system_orgs_with_old_numbers", CONFIRM_DAYS):
        with tenant_session(org_id) as s:
            old = list(s.scalars(select(PostNumbers).join(SocialAccount, SocialAccount.id == PostNumbers.social_account_id).where(
                SocialAccount.platform == "youtube", PostNumbers.captured_at <= func.now() - timedelta(days=CONFIRM_DAYS))
                .order_by(PostNumbers.post_id).with_for_update(of=PostNumbers)))
            for r in old:
                r.captured_at = None
                r.missing = r.missing or "YouTube could not be asked for 30 days, so its older numbers were deleted."
                for k in FIELDS:
                    setattr(r, k, None)
            s.execute(delete(Snapshot).where(Snapshot.post_id.in_([r.post_id for r in old])))
