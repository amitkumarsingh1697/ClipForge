from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AnyHttpUrl, BaseModel, Field, StringConstraints

from app.core.context import Context
from app.core.paging import after, marker
from app.modules.campaigns import service
from app.modules.clients import service as clients
from app.modules.clients.routes import Person
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input, Name

router = APIRouter(prefix="/orgs/{org_id}/campaigns", tags=["campaigns"])
See = Annotated[Context, Depends(require("sources.create", "review.internal"))]
Manage = Annotated[Context, Depends(require("campaigns.manage"))]
Status = Literal["draft", "active", "paused", "completed", "archived"]
Platform = Literal["youtube", "instagram", "facebook", "tiktok"]
Words = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^[^\x00]*$")]
Pillar = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]*$")]


class Brief(Input):
    goal: Words | None = None
    audience: Words | None = None
    pillars: Annotated[list[Pillar], Field(max_length=12)] = []  # the subjects that keep coming back
    notes: Words | None = None
    target_clips: Annotated[int, Field(ge=1, le=10_000)] | None = None
    target_views: Annotated[int, Field(ge=1, le=10_000_000_000)] | None = None


Tag = Annotated[str, StringConstraints(pattern=r"^\w{1,60}$")]
Login = Annotated[str, StringConstraints(pattern=r"^[\w.-]{1,60}$")]
Marketplace = Literal["whop", "contentrewards", "vyro", "clipaffiliates", "promote", "clipster", "clippingnet", "kick", "direct", "other"]


class Pay(Input):
    """Somebody pays for the views of these clips. The words go into the texts of clips that are made from now on."""
    marketplace: Marketplace = "other"
    page: AnyHttpUrl | None = None    # where the links are handed in
    videos: AnyHttpUrl | None = None  # what the clips are cut from
    rate_minor: Annotated[int, Field(ge=1, le=10**9)] | None = None  # for 1,000 views, in paise or cents
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "USD"
    hashtags: Annotated[list[Tag], Field(max_length=10)] = []  # without #
    mentions: Annotated[list[Login], Field(max_length=10)] = []  # without @


class Fields(Input):
    platforms: Annotated[set[Platform], Field(max_length=4)] = set()
    starts_on: date | None = None
    ends_on: date | None = None
    budget_minor: Annotated[int, Field(ge=0, le=10**13)] | None = None  # in paise or cents, with the currency
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    owner_id: uuid.UUID | None = None  # a member
    brief: Brief = Brief()
    pay: Pay | None = None


class NewCampaign(Fields):
    brand_id: uuid.UUID  # it belongs to the brand's client
    name: Name
    status: Status = "active"


class CampaignPatch(Fields):
    """Only what is sent changes."""
    base_version: int
    name: Name | None = None
    status: Status | None = None


class CampaignOut(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    brand_id: uuid.UUID
    name: str
    status: Status
    platforms: list[Platform]
    starts_on: date | None
    ends_on: date | None
    budget_minor: int | None
    currency: str | None
    owner: Person | None
    brief: Brief
    pay: Pay | None
    version: int
    projects: int
    projects_done: int
    clips_ready: int
    created_at: datetime


class CampaignPage(BaseModel):
    items: list[CampaignOut]
    next_cursor: str | None


def _values(body: Fields) -> dict:
    values = {k: getattr(body, k) for k in body.model_fields_set - {"brand_id", "base_version"}}
    for required in ("name", "status"):
        if values.get(required, "") is None:
            del values[required]
    if "owner_id" in values:
        values["owner_membership_id"] = values.pop("owner_id")
    if "platforms" in values:
        values["platforms"] = sorted(values["platforms"])
    if "brief" in values:
        values["brief"] = body.brief.model_dump(exclude_none=True)
    if values.get("pay"):
        values["pay"] = body.pay.model_dump(mode="json")
    return values


def _out(ctx: Context, found: list) -> list[CampaignOut]:
    counts = service.counts(ctx, [c.id for c in found])
    people = clients.names(ctx, [c.owner_membership_id for c in found])
    same = ("id", "client_id", "brand_id", "name", "status", "platforms", "starts_on", "ends_on", "budget_minor",
            "currency", "version", "created_at")
    return [CampaignOut(**{k: getattr(c, k) for k in same}, brief=Brief(**c.brief),
                        pay=Pay(**c.pay) if c.pay else None,
                        owner=people.get(c.owner_membership_id), projects=counts[c.id][0],
                        projects_done=counts[c.id][1], clips_ready=counts[c.id][2]) for c in found]


@router.get("")
def list_campaigns(ctx: See, client_id: uuid.UUID | None = None, status: Status | None = None,
                   q: Annotated[str | None, Query(max_length=100)] = None, cursor: str | None = None,
                   limit: Annotated[int, Query(ge=1, le=100)] = 50) -> CampaignPage:
    """Archived campaigns appear only when asked for."""
    rows = service.listing(ctx, limit + 1, after(cursor, datetime), client_id, status, q)
    more = marker(rows[limit - 1].created_at, rows[limit - 1].id) if len(rows) > limit else None
    return CampaignPage(items=_out(ctx, rows[:limit]), next_cursor=more)


@router.post("", status_code=201)
def create_campaign(body: NewCampaign, ctx: Manage) -> CampaignOut:
    return _out(ctx, [service.create(ctx, body.brand_id, {"status": body.status} | _values(body))])[0]


@router.get("/{campaign_id}")
def get_campaign(campaign_id: uuid.UUID, ctx: See) -> CampaignOut:
    return _out(ctx, [service.get(ctx, campaign_id)])[0]


@router.patch("/{campaign_id}")
def change_campaign(campaign_id: uuid.UUID, body: CampaignPatch, ctx: Manage) -> CampaignOut:
    return _out(ctx, [service.change(ctx, campaign_id, body.base_version, _values(body))])[0]
