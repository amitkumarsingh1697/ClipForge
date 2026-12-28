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
from app.modules.audit.service import Actor, address, record
from app.modules.clients import service as clients
from app.modules.clients.models import Client
from app.modules.content.models import Clip, ClipVersion, ContentProject
from app.modules.notifications import service as notifications
from app.modules.notifications.service import person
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


def client_request(s: TenantSession, ctx: Context, row: Clip, number: int, note: str | None = None) -> ApprovalRequest:
    """The open question to the client about the newest version. Lock the clip first. It is asked now if nobody has yet."""
    policy = s.scalar(select(Client.approval_policy).where(Client.id == row.client_id))
    current = _current(s, row, number)
    name = row.title or "This clip"
    if not policy["client"]:
        raise ApiError(409, "wrong_state", "This client's approval is not needed. You can change that in the client's settings.")
    if row.review_status == "client_review":
        return s.scalars(select(ApprovalRequest).where(ApprovalRequest.clip_id == row.id, ApprovalRequest.stage == "client",
                                                       ApprovalRequest.status == "pending")).one()
    ready = ("internal_approved",) if policy["internal"] else ("draft", "changes_requested", "rejected", "internal_approved")
    if row.review_status == "approved":
        raise ApiError(409, "wrong_state", f"“{name}” is already approved.")
    if row.review_status not in ready:
        raise ApiError(409, "wrong_state", f"“{name}” has to be approved by a colleague first.")
    made = ApprovalRequest(client_id=row.client_id, clip_id=row.id, version_id=current.id, stage="client", note=note,
                           requested_by=ctx.user_id, requested_label=ctx.user_label)
    s.add(made)
    state.set_clip(s, row, "client_review")
    return made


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
        tell(s, ctx, state.asked(made.id), row, "{who} asks you to review {clip}", ("review_asked", "review.internal"),
             excerpt=note)


def open_request(s: TenantSession, allowed: Any, request_id: uuid.UUID) -> tuple[ApprovalRequest, Clip]:
    """The clip is locked first, as everywhere, so a decision and an edit can't pass each other."""
    found = s.scalar(select(ApprovalRequest).where(ApprovalRequest.id == request_id, allowed))
    if found is None:
        raise ApiError(404, "not_found", "This request was not found.")
    row = s.scalars(select(Clip).where(Clip.id == found.clip_id).with_for_update()).one()
    s.refresh(found, with_for_update=True)
    return found, row


def _mine(ctx: Context) -> Any:
    return ApprovalRequest.client_id.in_(clients.visible_ids(ctx))


def withdraw(ctx: Context, request_id: uuid.UUID) -> uuid.UUID:
    with ctx.session() as s:
        found, row = open_request(s, _mine(ctx), request_id)
        if found.status != "pending":
            raise ApiError(409, "wrong_state", "This was already decided.")
        found.status = "cancelled"
        notifications.over(s, state.asked(found.id))
        policy = s.scalar(select(Client.approval_policy).where(Client.id == row.client_id))
        state.set_clip(s, row, "internal_approved" if found.stage == "client" and policy["internal"] else "draft")
        record(s, ctx, "clip.review_withdrawn", "clip", row.id, client_id=row.client_id, title=row.title)
        return row.id


def decide(ctx: Context, request_id: uuid.UUID, decision: str, reason: str | None, content_hash: str) -> uuid.UUID:
    with ctx.session() as s:
        found, row = open_request(s, _mine(ctx), request_id)
        if found.stage != "internal":
            raise ApiError(403, "forbidden", "Only the client decides about this.")
        settle(s, ctx, found, row, decision, reason, content_hash)
        return row.id


def write_down(ctx: Context, clip_id: uuid.UUID, version: int, decision: str, on_behalf_of: str, reason: str) -> None:
    """What the client said on the phone or in a message. It is stored as written down by this colleague."""
    with ctx.session() as s:
        row = _clip(s, ctx, clip_id, lock=True)
        found = client_request(s, ctx, row, version)
        s.flush()
        settle(s, ctx, found, row, decision, reason, s.get(ClipVersion, found.version_id).content_hash.hex(),
               on_behalf_of=on_behalf_of)


def settle(s: TenantSession, who: Actor, found: ApprovalRequest, row: Clip, decision: str, reason: str | None,
           content_hash: str, on_behalf_of: str | None = None, link_id: uuid.UUID | None = None) -> None:
    """The one place where a decision is made. It counts for exactly the version with this hash."""
    current = s.get(ClipVersion, found.version_id)
    if found.status == "superseded" or current.content_hash.hex() != content_hash or row.current_version_id != current.id:
        raise ApiError(409, "version_changed", "This clip was changed in the meantime. Look at the newest version first.")
    if found.status != "pending":
        raise ApiError(409, "wrong_state", "This was already decided.")
    s.add(ApprovalDecision(request_id=found.id, decision=decision, reason=reason, content_hash=current.content_hash,
                           user_id=who.user_id, link_id=link_id, on_behalf_of=on_behalf_of, actor_label=who.user_label,
                           ip=address(who.ip)))
    found.status = decision
    notifications.over(s, state.asked(found.id))
    policy = s.scalar(select(Client.approval_policy).where(Client.id == row.client_id))
    needs_client = found.stage == "internal" and policy["client"]
    state.set_clip(s, row, "internal_approved" if decision == "approved" and needs_client else decision)
    said_by = {"on_behalf_of": on_behalf_of} if on_behalf_of else {}
    record(s, who, f"clip.{decision}", "clip", row.id, client_id=row.client_id, title=row.title, version=current.version,
           stage=found.stage, **said_by)
    did = {"approved": "approved {clip}", "changes_requested": "asks for changes to {clip}", "rejected": "rejected {clip}"}[decision]
    tell(s, who, f"decided:{found.id}", row, f"{{who}} {did}",
         ("reviewed" if found.stage == "internal" else "client_answered", concerned(s, row) | {found.requested_by}),
         excerpt=reason, name=f"{on_behalf_of} (client)" if on_behalf_of else None)


def concerned(s: TenantSession, row: Clip) -> set[uuid.UUID | None]:
    """The members whose work this clip is."""
    return {row.editor_membership_id, s.scalar(select(ContentProject.owner_membership_id).where(ContentProject.id == row.project_id))}


def tell(s: TenantSession, who: Actor, event: str, row: Clip, words: str, *groups: tuple, excerpt: str | None = None,
         name: str | None = None, but: uuid.UUID | None = None) -> None:
    """About a clip. People of the client have their own page for that."""
    words = words.replace("{who}", name or person(who.user_label)).replace("{clip}", f"“{row.title}”" if row.title else "a clip")
    ours, theirs = [g for g in groups if not notifications.KINDS[g[0]].client], [g for g in groups if notifications.KINDS[g[0]].client]
    for path, some in ((f"clips/{row.id}/review", ours), ("review", theirs)):
        if some:
            notifications.tell(s, who, event, row.client_id, words, path, *some, clip_id=row.id, excerpt=excerpt, but=but)


# ---------------------------------------------------------------- comments
def comments(ctx: Context, clip_id: uuid.UUID) -> list[tuple[Comment, int]]:
    """With the number of the version each one is about."""
    with ctx.session() as s:
        _clip(s, ctx, clip_id)
        return [tuple(r) for r in s.execute(
            select(Comment, ClipVersion.version).join(ClipVersion, ClipVersion.id == Comment.version_id)
            .where(Comment.clip_id == clip_id).order_by(Comment.created_at, Comment.id))]


def comment(ctx: Context, clip_id: uuid.UUID, version: int, body: str, at_s: float | None, parent_id: uuid.UUID | None,
            mentions: Iterable[uuid.UUID], visibility: str = "internal") -> None:
    if visibility == "client":
        ctx.need("clients.manage", "posts.schedule")  # those who talk to clients
    with ctx.session() as s:
        row = _clip(s, ctx, clip_id)
        mentions = set(mentions)
        for member_id in mentions:
            clients.check_staff(s, row.client_id, member_id)
        add_comment(s, ctx, row, version, body, at_s, parent_id, visibility, mentions=sorted(mentions))


def add_comment(s: TenantSession, who: Actor, row: Clip, version: int, body: str, at_s: float | None,
                parent_id: uuid.UUID | None, visibility: str, from_client: bool = False,
                asked_by: Iterable[uuid.UUID | None] = (), **more: Any) -> None:
    about, parent = s.scalar(select(ClipVersion).where(ClipVersion.clip_id == row.id, ClipVersion.version == version)), None
    if about is None:
        raise ApiError(404, "not_found", "This clip has no such finished version.")
    if parent_id:  # an answer belongs to what it answers
        parent = s.scalar(select(Comment).where(Comment.id == parent_id, Comment.clip_id == row.id))
        # The client must not get an answer to something they can't see
        if parent is None or parent.parent_id or visibility == "client" and parent.visibility != "client":
            raise ApiError(404, "not_found", "This comment was not found.")
        about, at_s = s.get(ClipVersion, parent.version_id), parent.at_s
    elif at_s is not None and at_s > about.duration_s + 0.5:
        raise ApiError(422, "invalid", "This moment is after the end of the clip.", fields={"at_s": "too late"})
    made = Comment(client_id=row.client_id, clip_id=row.id, version_id=about.id, parent_id=parent_id, at_s=at_s, body=body,
                   visibility=visibility, user_id=who.user_id, actor_label=who.user_label, **more)
    s.add(made)
    s.flush()
    record(s, who, "comment.added", "clip", row.id, client_id=row.client_id, title=row.title, version=about.version)
    readers = concerned(s, row) | {parent.user_id if parent else None}
    groups = [("client_answered" if from_client else "commented", readers | set(asked_by))]
    if visibility == "client" and not from_client:
        groups.append(("agency_wrote", "review.client"))
    if made.mentions:
        tell(s, who, f"comment:{made.id}", row, "{who} mentioned you at {clip}", ("mentioned", made.mentions), excerpt=body)
    tell(s, who, f"comment:{made.id}", row, "{who} commented on {clip}", *groups, excerpt=body)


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
