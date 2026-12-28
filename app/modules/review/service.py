"""Asking for approval, deciding, and commenting. A decision is about one version, named by its content hash."""
from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.audit.service import record
from app.modules.clients import service as clients
from app.modules.clients.models import Client
from app.modules.content.models import Clip, ClipVersion
from app.modules.production import jobs
from app.modules.review import state
from app.modules.review.models import ApprovalDecision, ApprovalRequest, Comment

Found = tuple[ApprovalRequest, ClipVersion, ApprovalDecision | None]


def _clip(s: TenantSession, ctx: Context, clip_id: uuid.UUID, lock: bool = False) -> Clip:
    q = select(Clip).where(Clip.id == clip_id, Clip.client_id.in_(clients.visible_ids(ctx)))
    row = s.scalar(q.with_for_update() if lock else q)
    if row is None:
        raise ApiError(404, "not_found", "This clip was not found.")
    return row


def _requests(ctx: Context):
    return (select(ApprovalRequest, ClipVersion, ApprovalDecision)
            .join(ClipVersion, ClipVersion.id == ApprovalRequest.version_id)
            .outerjoin(ApprovalDecision, ApprovalDecision.request_id == ApprovalRequest.id)
            .where(ApprovalRequest.client_id.in_(clients.visible_ids(ctx))))


def queue(ctx: Context, limit: int, after: tuple[datetime, uuid.UUID] | None, **filters: Any) -> list[Found]:
    """The one that waits the longest comes first."""
    q = _requests(ctx)
    for column, value in filters.items():
        if value is not None:
            q = q.where(getattr(ApprovalRequest, column) == value)
    if after:
        made, last = after
        q = q.where((ApprovalRequest.created_at > made)
                    | (ApprovalRequest.created_at == made) & (ApprovalRequest.id > last))
    with ctx.session() as s:
        return [tuple(r) for r in s.execute(q.order_by(ApprovalRequest.created_at, ApprovalRequest.id).limit(limit))]


def history(ctx: Context, clip_id: uuid.UUID) -> list[Found]:
    """Every request about a clip, the newest first."""
    with ctx.session() as s:
        _clip(s, ctx, clip_id)
        return [tuple(r) for r in s.execute(_requests(ctx).where(ApprovalRequest.clip_id == clip_id)
                                            .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id))]


def _current(s: TenantSession, row: Clip, number: int) -> ClipVersion:
    """The finished version this person looked at, if it is still the newest."""
    current = s.get(ClipVersion, row.current_version_id) if row.current_version_id else None
    if current and current.version != number:
        raise ApiError(409, "version_changed", "There is a newer version of this clip. Reload it first.")
    if current is None or row.render_status != "ready" or jobs.unfinished(s, row.id):
        raise ApiError(409, "wrong_state", "This clip is not ready yet.")
    return current


def ask(ctx: Context, clip_id: uuid.UUID, version: int, note: str | None, due_at: datetime | None) -> None:
    """Send the newest version to the colleagues who review."""
    with ctx.session() as s:
        row = _clip(s, ctx, clip_id, lock=True)
        current = _current(s, row, version)
        if row.review_status not in ("draft", "changes_requested", "rejected"):
            raise ApiError(409, "wrong_state", "This version was already sent for review.")
        made = ApprovalRequest(client_id=row.client_id, clip_id=row.id, version_id=current.id, stage="internal", note=note,
                               due_at=due_at, requested_by=ctx.user_id, requested_label=ctx.user_label)
        s.add(made)
        state.set_clip(s, row, "internal_review")
        record(s, ctx, "clip.sent_to_review", "clip", row.id, client_id=row.client_id, title=row.title, version=version)


def _open(s: TenantSession, ctx: Context, request_id: uuid.UUID) -> tuple[ApprovalRequest, Clip]:
    """The clip is locked first, as everywhere, so a decision and an edit can't pass each other."""
    q = select(ApprovalRequest).where(ApprovalRequest.id == request_id,
                                      ApprovalRequest.client_id.in_(clients.visible_ids(ctx)))
    found = s.scalar(q)
    if found is None:
        raise ApiError(404, "not_found", "This request was not found.")
    row = _clip(s, ctx, found.clip_id, lock=True)
    s.refresh(found, with_for_update=True)
    return found, row


def withdraw(ctx: Context, request_id: uuid.UUID) -> uuid.UUID:
    with ctx.session() as s:
        found, row = _open(s, ctx, request_id)
        if found.status != "pending":
            raise ApiError(409, "wrong_state", "This was already decided.")
        found.status = "cancelled"
        state.set_clip(s, row, "draft" if found.stage == "internal" else "internal_approved")
        record(s, ctx, "clip.review_withdrawn", "clip", row.id, client_id=row.client_id, title=row.title)
        return row.id


def decide(ctx: Context, request_id: uuid.UUID, decision: str, reason: str | None, content_hash: str) -> uuid.UUID:
    with ctx.session() as s:
        found, row = _open(s, ctx, request_id)
        if found.stage != "internal":
            raise ApiError(403, "forbidden", "Only the client decides about this.")
        current = s.get(ClipVersion, found.version_id)
        if found.status == "superseded" or current.content_hash.hex() != content_hash or row.current_version_id != current.id:
            raise ApiError(409, "version_changed", "This clip was changed in the meantime. Look at the newest version first.")
        if found.status != "pending":
            raise ApiError(409, "wrong_state", "This was already decided.")
        s.add(ApprovalDecision(request_id=found.id, decision=decision, reason=reason, content_hash=current.content_hash,
                               user_id=ctx.user_id, actor_label=ctx.user_label, ip=ctx.ip))
        found.status = decision
        policy = s.scalar(select(Client.approval_policy).where(Client.id == row.client_id))
        state.set_clip(s, row, "internal_approved" if decision == "approved" and policy["client"] else decision)
        record(s, ctx, f"clip.{decision}", "clip", row.id, client_id=row.client_id, title=row.title,
               version=current.version, stage=found.stage)
        return row.id


# ---------------------------------------------------------------- comments
def comments(ctx: Context, clip_id: uuid.UUID) -> list[tuple[Comment, int]]:
    """With the number of the version each one is about."""
    with ctx.session() as s:
        _clip(s, ctx, clip_id)
        return [tuple(r) for r in s.execute(
            select(Comment, ClipVersion.version).join(ClipVersion, ClipVersion.id == Comment.version_id)
            .where(Comment.clip_id == clip_id).order_by(Comment.created_at, Comment.id))]


def comment(ctx: Context, clip_id: uuid.UUID, version: int, body: str, at_s: float | None, parent_id: uuid.UUID | None,
            mentions: Iterable[uuid.UUID]) -> None:
    with ctx.session() as s:
        row = _clip(s, ctx, clip_id)
        about = s.scalar(select(ClipVersion).where(ClipVersion.clip_id == clip_id, ClipVersion.version == version))
        if about is None:
            raise ApiError(404, "not_found", "This clip has no such finished version.")
        visibility = "internal"
        if parent_id:  # an answer belongs to what it answers
            parent = s.scalar(select(Comment).where(Comment.id == parent_id, Comment.clip_id == clip_id))
            if parent is None or parent.parent_id:
                raise ApiError(404, "not_found", "This comment was not found.")
            about, at_s = s.get(ClipVersion, parent.version_id), parent.at_s
        elif at_s is not None and at_s > about.duration_s + 0.5:
            raise ApiError(422, "invalid", "This moment is after the end of the clip.", fields={"at_s": "too late"})
        mentions = set(mentions)
        for member_id in mentions:
            clients.check_staff(s, row.client_id, member_id)
        made = Comment(client_id=row.client_id, clip_id=row.id, version_id=about.id, parent_id=parent_id, at_s=at_s, body=body,
                       visibility=visibility, mentions=sorted(mentions), user_id=ctx.user_id, actor_label=ctx.user_label)
        s.add(made)
        s.flush()
        record(s, ctx, "comment.added", "clip", row.id, client_id=row.client_id, title=row.title, version=about.version)


def _comment(s: TenantSession, ctx: Context, comment_id: uuid.UUID) -> Comment:
    found = s.scalar(select(Comment).where(Comment.id == comment_id, Comment.client_id.in_(clients.visible_ids(ctx)))
                     .with_for_update())
    if found is None:
        raise ApiError(404, "not_found", "This comment was not found.")
    return found


def resolve(ctx: Context, comment_id: uuid.UUID, resolved: bool) -> uuid.UUID:
    with ctx.session() as s:
        found = _comment(s, ctx, comment_id)
        found.resolved_at = datetime.now(UTC) if resolved else None
        return found.clip_id


def delete_comment(ctx: Context, comment_id: uuid.UUID) -> None:
    """People take back their own words, not those of others."""
    with ctx.session() as s:
        found = _comment(s, ctx, comment_id)
        if found.user_id != ctx.user_id:
            raise ApiError(403, "forbidden", "Only the person who wrote this can delete it.")
        s.delete(found)
