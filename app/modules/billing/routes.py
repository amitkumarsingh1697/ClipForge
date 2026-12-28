from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.context import Context
from app.modules.billing import service
from app.modules.workspaces.deps import require

router = APIRouter(prefix="/orgs/{org_id}", tags=["usage"])


class UsageItem(BaseModel):
    what: Literal["clients", "seats", "processing_minutes", "storage_gb"]
    used: float
    limit: float | None  # none: no limit


class UsageOut(BaseModel):
    plan: str
    plan_name: str
    month_start: datetime  # for processing_minutes
    items: list[UsageItem]


@router.get("/usage")
def get_usage(ctx: Annotated[Context, Depends(require("org.manage", "billing.manage"))]) -> UsageOut:
    now = service.standing(ctx)
    return UsageOut(plan=now.plan, plan_name=now.name, month_start=now.month_start, items=[
        UsageItem(what=k, used=v, limit=now.limits.get(k)) for k, v in now.used.items()])
