"""Planning posts, and publishing them on time.

A post is refused, held or failed in words for people. What was approved is checked three times: when it is planned,
when its time has come, and just before the step that can't be undone.
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, select

from app.core import storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.running import switched_on
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.audit.service import record
from app.modules.billing import service as billing
from app.modules.clients import service as clients
from app.modules.clients.models import Client
from app.modules.content.models import Clip, ClipVersion, ContentProject
from app.modules.notifications import service as notifications
from app.modules.posts import rules
from app.modules.posts.models import Post
from app.modules.posts.publishers import PUBLISH, Out, Sending, Unclear, Wait, creator
from app.modules.review import state
from app.modules.social import platforms
from app.modules.social import service as social
from app.modules.social.models import SocialAccount
from app.modules.social.platforms import base, google

log = logging.getLogger(__name__)
LEASE = timedelta(minutes=5)            # longer than any single request may take
TOO_LATE = timedelta(hours=2)           # after that, a surprise post does more harm than none
RETRY = 60, 120, 300, 600               # seconds between tries while a platform is away; the last one repeats
SOON = timedelta(minutes=1)
MAX_AHEAD = timedelta(days=365)
OPEN = "scheduled", "publishing", "failed", "needs_check"
NOT_APPROVED = "The clip is not approved any more, because it was changed or somebody took the approval back."

Row = tuple[Post, SocialAccount, Clip | None, ClipVersion | None, uuid.UUID | None]


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- reading
def _rows(ctx: Context) -> Select:
    return (select(Post, SocialAccount, Clip, ClipVersion, ContentProject.campaign_id)
            .join(SocialAccount, SocialAccount.id == Post.social_account_id)
            .outerjoin(Clip, Clip.id == Post.clip_id).outerjoin(ClipVersion, ClipVersion.id == Post.version_id)
            .outerjoin(ContentProject, ContentProject.id == Clip.project_id)
            .where(Post.client_id.in_(clients.visible_ids(ctx))))


def listing(ctx: Context, start: datetime | None, end: datetime | None, clip_id: uuid.UUID | None, status: str | None,
            client_id: uuid.UUID | None, platform: str | None, campaign_id: uuid.UUID | None, limit: int) -> list[Row]:
    """In the order of time. A post counts at the moment it was published, or is planned for."""
    at = func.coalesce(Post.published_at, Post.publish_at)
    q = _rows(ctx)
    for found, wanted in ((Post.clip_id, clip_id), (Post.status, status), (Post.client_id, client_id),
                          (SocialAccount.platform, platform), (ContentProject.campaign_id, campaign_id)):
        if wanted is not None:
            q = q.where(found == wanted)
    if status is None:
        q = q.where(Post.status != "cancelled")
    if start:
        q = q.where(at >= start)
    if end:
        q = q.where(at < end)
    with ctx.session() as s:
        return [tuple(r) for r in s.execute(q.order_by(at, Post.id).limit(limit))]


def problem(row: Row) -> str | None:
    """What will stop a planned post, if nobody does something about it."""
    post, account, clip, _, _ = row
    if post.status != "scheduled":
        return None
    if clip is None or clip.review_status != "approved":
        return NOT_APPROVED
    if account.status != "connected":
        return "The account has to be connected again."
    if account.expires_at and account.expires_at < post.publish_at:
        return "The account's permission ends before that. Connect it again."
    return None


def choices(ctx: Context, account_id: uuid.UUID) -> dict:
    """What TikTok lets this account do at the moment. It wants people to choose from exactly that."""
    row = social.load(ctx, account_id)
    if row.platform != "tiktok":
        return {}
    try:
        return creator(social.tokens(ctx.org_id, account_id)[1])
    except base.PlatformError as e:
        raise ApiError(502, "platform_refused", str(e)) from None


# ---------------------------------------------------------------- planning
def _time(ctx: Context, at: datetime | None) -> datetime:
    """None is now. That needs the right to publish, and planning for the next minute is the same as now."""
    now = _now()
    if at is not None and at.tzinfo is None:
        raise ApiError(422, "invalid", "The time needs a time zone.", fields={"publish_at": "no time zone"})
    if at is None or at <= now + SOON:
        if at is not None and at < now - timedelta(minutes=5):
            raise ApiError(422, "invalid", "This time has passed.", fields={"publish_at": "This time has passed."})
        ctx.need("posts.publish")
        return now
    if at > now + MAX_AHEAD:
        raise ApiError(422, "invalid", "At most a year ahead.", fields={"publish_at": "At most a year ahead."})
    return at


def _approved(s: TenantSession, clip: Clip | None) -> ClipVersion | None:
    """The version that may be posted. The clip has to be locked."""
    if clip is None or clip.review_status != "approved" or clip.render_status != "ready" or not clip.current_version_id:
        return None
    return s.get(ClipVersion, clip.current_version_id)


def _check_account(s: TenantSession, client_id: uuid.UUID, account_id: uuid.UUID) -> SocialAccount:
    account = s.scalar(select(SocialAccount).where(
        SocialAccount.id == account_id, SocialAccount.client_id == client_id, SocialAccount.status != "disconnected"))
    if account is None:
        raise ApiError(404, "not_found", "This account does not belong to the clip's client.")
    if account.status != "connected":
        raise ApiError(409, "wrong_state", f"“{account.display_name}” has to be connected again first.")
    return account


def plan(ctx: Context, clip_id: uuid.UUID, version: int, at: datetime | None, wanted: dict[uuid.UUID, dict]) -> None:
    """The approved version of a clip, for some accounts. All or nothing."""
    when = _time(ctx, at)
    with ctx.session() as s:
        billing.need_open(s)  # what was planned before still goes out
        clip = s.scalar(select(Clip).where(Clip.id == clip_id, Clip.client_id.in_(clients.visible_ids(ctx))).with_for_update())
        if clip is None:
            raise ApiError(404, "not_found", "This clip was not found.")
        current = _approved(s, clip)
        if current is None:
            raise ApiError(409, "not_approved", "Only approved clips can be scheduled.")
        if current.version != version:
            raise ApiError(409, "version_changed", "There is a newer version of this clip. Reload it first.")
        if s.scalar(select(Client.status).where(Client.id == clip.client_id)) != "active":
            raise ApiError(409, "wrong_state", "This client is paused or archived, so nothing is posted for them.")
        there = dict(s.execute(select(Post.social_account_id, Post.status)
                               .where(Post.clip_id == clip_id, Post.status != "cancelled")).all())
        wrong = {}
        for account_id, options in wanted.items():
            account = _check_account(s, clip.client_id, account_id)
            why = rules.problem(account.platform, current)
            try:
                options = rules.options(account.platform, options)
            except ValueError as e:
                why = why or str(e)
            if account_id in there:
                why = ("It was planned there and not posted. Open that post to try it again or cancel it."
                       if there[account_id] == "failed" else "This clip is already planned or posted there.")
            if why:
                wrong[str(account_id)] = why
                continue
            post = Post(id=uuid.uuid4(), client_id=clip.client_id, clip_id=clip.id, version_id=current.id, created_by=ctx.user_id,
                        social_account_id=account_id, title=clip.title, options=options, publish_at=when)
            s.add(post)
            record(s, ctx, "post.scheduled", "post", post.id, client_id=clip.client_id, title=clip.title,
                   platform=account.platform, account=account.display_name, publish_at=when.isoformat())
        if wrong:
            raise ApiError(422, "invalid", next(iter(wrong.values())), fields=wrong)
        s.flush()
        state.follow(s, clip.project_id)


def _load(s: TenantSession, ctx: Context, post_id: uuid.UUID) -> Post:
    row = s.scalar(select(Post).where(Post.id == post_id, Post.client_id.in_(clients.visible_ids(ctx))).with_for_update())
    if row is None:
        raise ApiError(404, "not_found", "This post was not found.")
    return row


def _expect(row: Post, *status: str) -> None:
    if row.status not in status:
        raise ApiError(409, "wrong_state", {
            "scheduled": "This post is still planned.", "publishing": "This post is being published right now.",
            "published": "This was already posted.", "cancelled": "This post was cancelled.",
            "failed": "This post failed. Try it again instead.",
            "needs_check": "Look at the account first and say whether this was posted."}[row.status])


def _follow(s: TenantSession, row: Post) -> None:
    s.flush()
    if row.clip_id:
        state.follow(s, s.scalar(select(Clip.project_id).where(Clip.id == row.clip_id)))


def move(ctx: Context, post_id: uuid.UUID, at: datetime) -> None:
    when = _time(ctx, at)
    with ctx.session() as s:
        row = _load(s, ctx, post_id)
        _expect(row, "scheduled")
        before, row.publish_at = row.publish_at, when
        record(s, ctx, "post.moved", "post", row.id, client_id=row.client_id, title=row.title, before=before.isoformat(),
               publish_at=when.isoformat())


def cancel(ctx: Context, post_id: uuid.UUID) -> None:
    with ctx.session() as s:
        row = _load(s, ctx, post_id)
        _expect(row, "scheduled", "failed")
        row.status = "cancelled"
        notifications.over(s, _event(row))
        _follow(s, row)
        record(s, ctx, "post.cancelled", "post", row.id, client_id=row.client_id, title=row.title)


def stop_all(s: TenantSession) -> None:
    """The workspace is deleted. One that is being sent this very moment still goes out."""
    for row in s.scalars(select(Post).where(Post.status == "scheduled").with_for_update()):
        row.status = "cancelled"
        _follow(s, row)


def retry(ctx: Context, post_id: uuid.UUID, at: datetime | None) -> None:
    """A failed one is surely not posted, so it starts from nothing, with the version that is approved now."""
    when = _time(ctx, at)
    with ctx.session() as s:
        billing.need_open(s)
        seen = s.scalar(select(Post.clip_id).where(Post.id == post_id, Post.client_id.in_(clients.visible_ids(ctx))))
        clip = s.scalar(select(Clip).where(Clip.id == seen).with_for_update())  # the clip first, as everywhere
        row = _load(s, ctx, post_id)
        _expect(row, "failed")
        account = _check_account(s, row.client_id, row.social_account_id)
        current = _approved(s, clip)
        if current is None:
            raise ApiError(409, "not_approved", "The clip has to be approved first.")
        if why := rules.problem(account.platform, current):
            raise ApiError(422, "invalid", why)
        row.status, row.publish_at, row.version_id, row.title = "scheduled", when, current.id, clip.title
        row.progress, row.last_error, row.next_try_at, row.started_at = {}, None, None, None
        notifications.over(s, _event(row))
        _follow(s, row)
        record(s, ctx, "post.retried", "post", row.id, client_id=row.client_id, title=row.title, publish_at=when.isoformat())


def resolve(ctx: Context, post_id: uuid.UUID, posted: bool, link: str | None) -> None:
    """A person has looked at the account."""
    with ctx.session() as s:
        row = _load(s, ctx, post_id)
        _expect(row, "needs_check")
        if posted:
            row.status, row.permalink, row.published_at = "published", link, row.started_at or row.publish_at
            row.last_error, row.traits = None, _traits(s, row)
        else:
            row.status, row.last_error = "failed", "Somebody checked: it was not posted."
        notifications.over(s, _event(row))
        _follow(s, row)
        record(s, ctx, "post.checked", "post", row.id, client_id=row.client_id, title=row.title, posted=posted)


def make_public(ctx: Context, post_id: uuid.UUID) -> None:
    """For a video that went to YouTube as private or unlisted. The world sees it now, so the same rules apply as for a new post."""
    if not switched_on("publishing"):
        raise ApiError(503, "unavailable", "Posting is switched off for a moment. Try again later.")
    with ctx.session() as s:
        billing.need_open(s)
        row = _load(s, ctx, post_id)
        _expect(row, "published")
        account = _check_account(s, row.client_id, row.social_account_id)
        if account.platform != "youtube" or not row.external_id:
            raise ApiError(409, "wrong_state", "Only videos that ClipForge posted to YouTube can be made public here.")
        if s.scalar(select(Client.status).where(Client.id == row.client_id)) != "active":
            raise ApiError(409, "wrong_state", "The client is paused or archived.")
        current = _approved(s, s.get(Clip, row.clip_id) if row.clip_id else None)
        if current is None or current.id != row.version_id:
            raise ApiError(409, "not_approved", "The clip was changed or its approval was taken back since this was posted.")
        video_id = row.external_id
    try:
        seen = google.make_public(social.tokens(ctx.org_id, account.id)[1], video_id)
    except base.NeedsReconnect as e:
        social.lost(ctx.org_id, account.id, str(e))
        raise ApiError(409, "wrong_state", str(e)) from None
    except base.PlatformError as e:
        raise ApiError(502, "platform_refused", str(e)) from None
    with ctx.session() as s:
        row = _load(s, ctx, post_id)
        row.visibility = seen
        if seen == "public":
            record(s, ctx, "post.made_public", "post", row.id, client_id=row.client_id, title=row.title)
    if seen != "public":
        raise ApiError(502, "platform_refused", "YouTube kept the video as it was. YouTube Studio says why.")


# ---------------------------------------------------------------- publishing, in the courier
def publish_due(stopping: threading.Event | None = None) -> int:
    """One round. Several threads and processes can do this at the same time."""
    done = 0
    if not switched_on("publishing"):
        return done
    for org_id in workspaces_from("system_orgs_with_due_posts"):
        with tenant_session(org_id) as s:
            due = list(s.scalars(select(Post.id).where(_due()).order_by(Post.publish_at).limit(50)))
        for post_id in due:
            if stopping and stopping.is_set():
                return done
            try:
                done += _publish(org_id, post_id, stopping)
            except Exception:  # a mistake of ours must not stop the posts of others. The lease ends, and it is tried again
                log.exception("post %s", post_id)
    return done


def _due() -> Any:
    return ((Post.status == "scheduled") & (Post.publish_at <= func.now())
            | (Post.status == "publishing") & (func.coalesce(Post.claimed_until, Post.next_try_at) <= func.now()))


def _claim(org_id: uuid.UUID, post_id: uuid.UUID) -> tuple[Post, ClipVersion] | None:
    """Take a due post, if it may go out. The claim is what makes one worker its only worker."""
    with tenant_session(org_id) as s:
        clip = s.scalar(select(Clip).where(Clip.id == select(Post.clip_id).where(Post.id == post_id).scalar_subquery())
                        .with_for_update())
        row = s.scalar(select(Post).where(Post.id == post_id, _due()).with_for_update(skip_locked=True))
        if row is None:
            return None
        if row.status == "scheduled":
            late, version = _now() - row.publish_at, _approved(s, clip)
            why = None
            if late > TOO_LATE:
                why = "ClipForge was not running at the planned time. Choose a new one."
            elif s.scalar(select(Client.status).where(Client.id == row.client_id)) != "active":
                why = "The client is paused or archived."
            elif version is None:
                why = NOT_APPROVED
            else:
                why = rules.problem(s.get(SocialAccount, row.social_account_id).platform, version)
            if why:
                _end(s, row, "failed", why)
                return None
            row.status, row.version_id, row.title, row.started_at = "publishing", version.id, clip.title, _now()
        elif _now() - row.started_at > 2 * TOO_LATE:  # a mistake of ours stops it again and again
            _end(s, row, "needs_check" if row.progress.get("sent") else "failed", "Something went wrong in ClipForge.")
            return None
        else:
            version = s.get(ClipVersion, row.version_id)
        row.claim, row.claimed_until, row.next_try_at = uuid.uuid4(), _now() + LEASE, None
        return row, version


class _Lost(Exception):
    """Another worker has it now."""


def _publish(org_id: uuid.UUID, post_id: uuid.UUID, stopping: threading.Event | None) -> bool:
    found = _claim(org_id, post_id)
    if found is None:
        return False
    row, version = found
    claim = row.claim

    def mine(s: TenantSession) -> Post:
        now = s.scalar(select(Post).where(Post.id == post_id, Post.claim == claim).with_for_update())
        if now is None:
            raise _Lost
        return now

    def save(progress: dict) -> None:
        with tenant_session(org_id) as s:
            if progress.get("sent") and not row.progress.get("sent"):  # the last moment at which it can be stopped
                if stopping and stopping.is_set():
                    raise Wait(0)
                clip = s.scalar(select(Clip).where(Clip.id == row.clip_id).with_for_update())
                now = _approved(s, clip)
                if now is None or now.id != version.id:
                    raise base.Refused(NOT_APPROVED)
            kept = mine(s)
            kept.progress, kept.claimed_until = progress, _now() + LEASE
        row.progress = progress

    job = None
    try:
        account, tokens = social.tokens(org_id, row.social_account_id)
        job = Sending(account=account.external_id, tokens=tokens, texts=rules.texts(account.platform, version.copy),
                      options=row.options, size=version.bytes, progress=row.progress, _save=save,
                      read=lambda start, length: storage.read(version.video_key, start, length),
                      cover=(lambda: storage.read(version.cover_key)) if version.cover_key else None)
        out: Out | None = PUBLISH[account.platform](job)
        what = "published", None
    except _Lost:
        log.warning("post %s was taken over", post_id)
        return False
    except Wait as e:
        what, out = ("wait", None), None
        pause = timedelta(seconds=e.seconds)
    except base.Unavailable as e:
        tries = row.progress.get("tries", 0)
        what, out = ("wait", str(e)), None
        pause = timedelta(seconds=RETRY[min(tries, len(RETRY) - 1)])
        row.progress = {**row.progress, "tries": tries + 1}
    except base.NeedsReconnect as e:
        social.lost(org_id, row.social_account_id, str(e))
        what, out = ("needs_check" if row.progress.get("sent") else "failed", str(e)), None
    except Unclear as e:
        what, out = ("needs_check", str(e)), None
    except base.Refused as e:
        what, out = ("failed", str(e)), None

    status, why = what
    with tenant_session(org_id) as s:
        try:
            now = mine(s)
        except _Lost:
            return False
        now.progress = row.progress
        if status == "wait":
            if _now() - now.started_at > TOO_LATE:
                status = "needs_check" if row.progress.get("sent") else "failed"
                why = why or now.last_error or "The platform did not finish it in two hours."
            else:
                now.claim = now.claimed_until = None
                now.next_try_at, now.last_error = _now() + pause, why
                return False
        if out:
            now.external_id, now.permalink, now.visibility = out.external_id, out.link, out.visibility
        _end(s, now, status, why)
    return True


def _traits(s: TenantSession, row: Post) -> dict:
    """What can explain later how well it did (app/modules/analytics)."""
    clip, version = s.get(Clip, row.clip_id) if row.clip_id else None, s.get(ClipVersion, row.version_id) if row.version_id else None
    if clip is None or version is None:
        return {}
    spec = version.edit_spec
    hook = bool(spec.get("hook_text")) and spec.get("hook") is not False
    return {"seconds": round(version.duration_s, 1), "format": clip.format, "hook": hook,
            "hook_style": spec.get("hook_style") if hook else None,
            "captions": "none" if spec.get("captions") is False else spec.get("caption_style"),
            "goal": (clip.engine_meta.get("why") or {}).get("strategy")}


def _event(row: Post) -> str:
    return f"post:{row.id}"


def _end(s: TenantSession, row: Post, status: str, why: str | None) -> None:
    row.status, row.last_error, row.claim, row.claimed_until, row.next_try_at = status, why, None, None, None
    if status == "published":
        row.published_at = _now()
        row.traits = _traits(s, row)
    _follow(s, row)
    account = s.get(SocialAccount, row.social_account_id)
    where = f"{platforms.LABELS[account.platform]} “{account.display_name}”"
    name = f"“{row.title}”" if row.title else "A clip"
    notifications.forget(s, _event(row))  # an earlier try
    words, kind = {
        "published": (f"{name} is on {where}", "posted"),
        "failed": (f"{name} was not posted on {where}", "post_failed"),
        "needs_check": (f"Check whether {name} is on {where}", "post_failed")}[status]
    project_id, owner = s.execute(select(ContentProject.id, ContentProject.owner_membership_id)
                                  .join(Clip, Clip.project_id == ContentProject.id).where(Clip.id == row.clip_id)).one()
    who = {row.created_by, owner}
    groups = [(kind, who)] if kind == "posted" else [(kind, who), (kind, "posts.schedule")]
    notifications.tell(s, None, _event(row), row.client_id, words, f"projects/{project_id}?clip={row.clip_id}", *groups, clip_id=row.clip_id,
                       excerpt=why)
    log.info("post %s: %s", row.id, status)
