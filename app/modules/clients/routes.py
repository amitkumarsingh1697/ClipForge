from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints

from app.core.context import Context
from app.core.errors import ApiError
from app.modules.clients import service
from app.modules.workspaces.deps import Member, require
from app.modules.workspaces.schemas import Input, Name, Timezone

router = APIRouter(prefix="/orgs/{org_id}/clients", tags=["clients"])
Create = Annotated[Context, Depends(require("clients.create"))]
Manage = Annotated[Context, Depends(require("clients.manage"))]
Status = Literal["active", "paused", "archived"]
Company = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class NewClient(Input):
    name: Name
    company: Company | None = None
    website: AnyHttpUrl | None = None
    timezone: Timezone | None = None
    rights_attested: bool = False


class ClientPatch(Input):
    name: Name | None = None
    company: Company | None = None
    website: AnyHttpUrl | None = None
    timezone: Timezone | None = None
    status: Status | None = None
    rights_attested: Literal[True] | None = None


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    company: str | None
    website: str | None
    timezone: str | None
    status: str
    rights_attested_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ClientPage(BaseModel):
    items: list[ClientOut]
    next_cursor: str | None


class Team(Input):
    member_ids: Annotated[set[uuid.UUID], Field(max_length=500)]


def _cursor(client) -> str:
    return base64.urlsafe_b64encode(json.dumps([client.name, str(client.id)]).encode()).decode()


def _after(cursor: str | None) -> tuple[str, uuid.UUID] | None:
    if not cursor:
        return None
    try:
        name, last = json.loads(base64.urlsafe_b64decode(cursor))
        return str(name), uuid.UUID(last)
    except (ValueError, TypeError, AttributeError):
        raise ApiError(422, "invalid", "This page marker is not valid.", fields={"cursor": "not valid"}) from None


@router.get("")
def list_clients(ctx: Member, status: Status | None = None, cursor: str | None = None,
                 limit: Annotated[int, Query(ge=1, le=100)] = 50) -> ClientPage:
    """Archived clients appear only when asked for."""
    rows = service.clients(ctx, limit + 1, _after(cursor), status)
    page = rows[:limit]
    return ClientPage(items=[ClientOut.model_validate(c) for c in page],
                      next_cursor=_cursor(page[-1]) if len(rows) > limit else None)


@router.post("", status_code=201)
def create_client(body: NewClient, ctx: Create) -> ClientOut:
    return ClientOut.model_validate(service.create(ctx, body.model_dump(mode="json")))


@router.get("/{client_id}")
def get_client(client_id: uuid.UUID, ctx: Member) -> ClientOut:
    return ClientOut.model_validate(service.get(ctx, client_id))


@router.patch("/{client_id}")
def change_client(client_id: uuid.UUID, body: ClientPatch, ctx: Manage) -> ClientOut:
    values = body.model_dump(mode="json", exclude_unset=True)
    for required in ("name", "status"):
        if values.get(required, "") is None:
            del values[required]
    return ClientOut.model_validate(service.change(ctx, client_id, values))


@router.get("/{client_id}/team")
def get_team(client_id: uuid.UUID, ctx: Manage) -> Team:
    return Team(member_ids=service.team(ctx, client_id))


@router.put("/{client_id}/team")
def set_team(client_id: uuid.UUID, body: Team, ctx: Manage) -> Team:
    service.set_team(ctx, client_id, body.member_ids)
    return body
