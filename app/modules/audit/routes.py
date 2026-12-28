from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.core.context import Context
from app.modules.audit import service
from app.modules.workspaces.deps import require

router = APIRouter(prefix="/orgs/{org_id}", tags=["audit"])


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor_user: uuid.UUID | None
    actor_label: str
    action: str
    subject_type: str
    subject_id: str
    client_id: uuid.UUID | None
    detail: dict
    occurred_at: datetime


class EventPage(BaseModel):
    items: list[EventOut]
    next_cursor: int | None


@router.get("/audit-events")
def list_events(ctx: Annotated[Context, Depends(require("audit.view"))], client_id: uuid.UUID | None = None,
                cursor: int | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50) -> EventPage:
    rows = service.events(ctx, limit + 1, cursor, client_id)
    page = rows[:limit]
    return EventPage(items=[EventOut.model_validate(r) for r in page],
                     next_cursor=page[-1].id if len(rows) > limit else None)
