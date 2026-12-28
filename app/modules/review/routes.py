from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.core.context import Context
from app.core.paging import after, marker
from app.modules.clients import service as clients
from app.modules.clients.routes import Person
from app.modules.content import service as content
from app.modules.content.routes import clips_out
from app.modules.content.schemas import ClipOut
from app.modules.review import service
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input, Name

router = APIRouter(prefix="/orgs/{org_id}", tags=["review"])
See = Annotated[Context, Depends(require("sources.create", "review.internal"))]
Edit = Annotated[Context, Depends(require("clips.edit"))]
Decide = Annotated[Context, Depends(require("review.internal"))]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000, pattern=r"^[^\x00]*$")]
Client = Annotated[Context, Depends(require("clients.manage", "posts.schedule"))]
Decision = Literal["approved", "changes_requested", "rejected"]
RequestStatus = Literal["pending", "approved", "changes_requested", "rejected", "superseded", "cancelled"]
ReviewStage = Literal["internal", "client"]


class NewRequest(Input):
    version: Annotated[int, Field(ge=1)]  # the version this person looked at; it must be the newest
    note: Body | None = None
    due_at: datetime | None = None


class NewDecision(Input):
    decision: Decision
    reason: Body | None = None
    content_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]  # of the version this person looked at

    @model_validator(mode="after")
    def _reason(self) -> NewDecision:
        if self.decision != "approved" and not self.reason:
            raise ValueError("Say what should change.")
        return self


class HeardDecision(Input):
    """What the client said on the phone or in a message."""
    version: Annotated[int, Field(ge=1)]
    decision: Decision
    on_behalf_of: Name  # who said it
    reason: Body  # what they said, when and how


class DecisionOut(BaseModel):
    decision: Decision
    reason: str | None
    by: str
    on_behalf_of: str | None  # the client's person, when a colleague wrote the decision down
    at: datetime


class RequestOut(BaseModel):
    id: uuid.UUID
    clip_id: uuid.UUID
    stage: ReviewStage
    status: RequestStatus
    version: int
    content_hash: str
    note: str | None
    requested_by: str
    due_at: datetime | None
    created_at: datetime
    decision: DecisionOut | None


class Waiting(BaseModel):
    request: RequestOut
    clip: ClipOut


class ApprovalPage(BaseModel):
    items: list[Waiting]
    next_cursor: str | None


class RequestList(BaseModel):
    items: list[RequestOut]


class NewComment(Input):
    version: Annotated[int, Field(ge=1)]
    body: Body
    at_s: Annotated[float, Field(ge=0)] | None = None  # a moment in the finished video
    parent_id: uuid.UUID | None = None  # an answer takes the version and the moment of what it answers
    mentions: Annotated[list[uuid.UUID], Field(max_length=20)] = []
    visibility: Literal["internal", "client"] = "internal"


class CommentPatch(Input):
    resolved: bool


class CommentOut(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    version: int
    at_s: float | None
    body: str
    visibility: Literal["internal", "client"]
    author: str
    from_client: bool
    mine: bool
    mentions: list[Person]
    resolved_at: datetime | None
    created_at: datetime


class CommentList(BaseModel):
    items: list[CommentOut]  # the oldest first


def _name(label: str) -> str:
    return label.rsplit(" <", 1)[0]


def _request(r, version, decision) -> RequestOut:
    made = decision and DecisionOut(decision=decision.decision, reason=decision.reason, by=_name(decision.actor_label),
                                    on_behalf_of=decision.on_behalf_of,
                                    at=decision.decided_at)
    return RequestOut(id=r.id, clip_id=r.clip_id, stage=r.stage, status=r.status, version=version.version,
                      content_hash=version.content_hash.hex(), note=r.note, requested_by=_name(r.requested_label),
                      due_at=r.due_at, created_at=r.created_at, decision=made)


def _clip_out(ctx: Context, clip_id: uuid.UUID) -> ClipOut:
    return clips_out(ctx, [content.clip(ctx, clip_id)])[0]


@router.get("/approvals")
def list_approvals(ctx: See, stage: ReviewStage | None = None, status: RequestStatus = "pending",
                   client_id: uuid.UUID | None = None, cursor: str | None = None,
                   limit: Annotated[int, Query(ge=1, le=100)] = 50) -> ApprovalPage:
    """The one that waits the longest comes first."""
    rows = service.queue(ctx, limit + 1, after(cursor, datetime), stage=stage, status=status, client_id=client_id)
    more = marker(rows[limit - 1][0].created_at, rows[limit - 1][0].id) if len(rows) > limit else None
    rows = rows[:limit]
    clips = {c.id: c for c in clips_out(ctx, content.clips_by_id(ctx, [r[0].clip_id for r in rows]))}
    return ApprovalPage(items=[Waiting(request=_request(*r), clip=clips[r[0].clip_id]) for r in rows if r[0].clip_id in clips],
                        next_cursor=more)


@router.get("/clips/{clip_id}/approval-requests")
def list_requests(clip_id: uuid.UUID, ctx: See) -> RequestList:
    """All about one clip, the newest first."""
    return RequestList(items=[_request(*r) for r in service.history(ctx, clip_id)])


@router.post("/clips/{clip_id}/approval-requests")
def ask(clip_id: uuid.UUID, body: NewRequest, ctx: Edit) -> ClipOut:
    service.ask(ctx, clip_id, body.version, body.note, body.due_at)
    return _clip_out(ctx, clip_id)


@router.delete("/approval-requests/{request_id}")
def withdraw(request_id: uuid.UUID, ctx: Edit) -> ClipOut:
    return _clip_out(ctx, service.withdraw(ctx, request_id))


@router.post("/approval-requests/{request_id}/decisions")
def decide(request_id: uuid.UUID, body: NewDecision, ctx: Decide) -> ClipOut:
    return _clip_out(ctx, service.decide(ctx, request_id, body.decision, body.reason, body.content_hash))


@router.post("/clips/{clip_id}/client-decision")
def write_down(clip_id: uuid.UUID, body: HeardDecision, ctx: Client) -> ClipOut:
    """Nobody at the agency can decide for the client. This is stored as written down by this colleague."""
    service.write_down(ctx, clip_id, body.version, body.decision, body.on_behalf_of, body.reason)
    return _clip_out(ctx, clip_id)


@router.get("/clips/{clip_id}/comments")
def list_comments(clip_id: uuid.UUID, ctx: See) -> CommentList:
    found = service.comments(ctx, clip_id)
    people = clients.names(ctx, [m for c, _ in found for m in c.mentions])
    theirs = clients.external_users(ctx, {c.user_id for c, _ in found if c.visibility == "client"})
    return CommentList(items=[CommentOut(
        id=c.id, parent_id=c.parent_id, version=version, at_s=c.at_s, body=c.body, visibility=c.visibility,
        author=_name(c.actor_label), from_client=c.link_id is not None or c.user_id in theirs, mine=c.user_id == ctx.user_id, mentions=[people[m] for m in c.mentions if m in people],
        resolved_at=c.resolved_at, created_at=c.created_at) for c, version in found])


@router.post("/clips/{clip_id}/comments")
def add_comment(clip_id: uuid.UUID, body: NewComment, ctx: See) -> CommentList:
    service.comment(ctx, clip_id, body.version, body.body, body.at_s, body.parent_id, body.mentions, body.visibility)
    return list_comments(clip_id, ctx)


@router.patch("/comments/{comment_id}")
def change_comment(comment_id: uuid.UUID, body: CommentPatch, ctx: See) -> CommentList:
    return list_comments(service.resolve(ctx, comment_id, body.resolved), ctx)


@router.delete("/comments/{comment_id}", status_code=204)
def delete_comment(comment_id: uuid.UUID, ctx: See) -> None:
    """Only one's own. Its answers go with it."""
    service.delete_comment(ctx, comment_id)
