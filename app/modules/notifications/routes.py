from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.core.paging import after, marker
from app.modules.notifications import service
from app.modules.workspaces.deps import Member
from app.modules.workspaces.schemas import Input

router = APIRouter(prefix="/orgs/{org_id}", tags=["notifications"])
KindName = Literal["review_asked", "reviewed", "client_answered", "mentioned", "commented", "assigned", "video_ready",
                   "failed", "account_broken", "posted", "post_failed", "report_ready", "report_sent", "billing", "client_asked", "agency_wrote"]


class NoticeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: KindName
    client_id: uuid.UUID | None  # none: about the workspace
    text: str
    excerpt: str | None
    path: str  # of the page in the web app, inside the workspace
    read_at: datetime | None
    created_at: datetime


class NoticePage(BaseModel):
    items: list[NoticeOut]
    unread: int
    next_cursor: str | None


class Read(Input):
    ids: Annotated[list[uuid.UUID], Field(max_length=200)] | None = None  # none: all of them


class Choice(Input):
    kind: KindName
    app: bool | None = None  # none: this kind is not shown in the app
    email: bool


class Choices(Input):
    items: Annotated[list[Choice], Field(max_length=30)]


@router.get("/notifications")
def list_notifications(ctx: Member, limit: Annotated[int, Query(ge=1, le=100)] = 30, cursor: str | None = None) -> NoticePage:
    """What this member was told, the newest first."""
    rows, unread = service.listing(ctx, limit + 1, after(cursor, datetime))
    more = marker(rows[limit - 1].created_at, rows[limit - 1].id) if len(rows) > limit else None
    return NoticePage(items=[NoticeOut.model_validate(r) for r in rows[:limit]], unread=unread, next_cursor=more)


@router.post("/notifications/read", status_code=204)
def mark_read(body: Read, ctx: Member) -> None:
    service.read(ctx, body.ids)


@router.get("/notification-choices")
def get_choices(ctx: Member) -> Choices:
    """Which kinds this member gets, and how."""
    return Choices.model_validate({"items": service.choices(ctx)})


@router.put("/notification-choices")
def put_choices(body: Choices, ctx: Member) -> Choices:
    service.choose(ctx, {c.kind: (c.app, c.email) for c in body.items})
    return get_choices(ctx)
