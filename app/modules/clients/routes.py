from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.context import Context
from app.core.paging import after, marker
from app.modules.clients import service
from app.modules.workspaces.deps import Member, require
from app.modules.workspaces.schemas import Input, Name, Timezone

router = APIRouter(prefix="/orgs/{org_id}/clients", tags=["clients"])
Create = Annotated[Context, Depends(require("clients.create"))]
Manage = Annotated[Context, Depends(require("clients.manage"))]
Work = Annotated[Context, Depends(require("sources.create", "review.internal"))]
Status = Literal["active", "paused", "archived"]
Company = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class NewClient(Input):
    name: Name
    company: Company | None = None
    website: AnyHttpUrl | None = None
    timezone: Timezone | None = None
    rights_attested: bool = False


class ApprovalPolicy(Input):
    """Who must approve a clip before it can be published."""
    internal: bool  # a colleague who reviews
    client: bool

    @model_validator(mode="after")
    def _someone(self) -> ApprovalPolicy:
        if not (self.internal or self.client):
            raise ValueError("At least one approval is needed.")
        return self


class ClientPatch(Input):
    name: Name | None = None
    company: Company | None = None
    website: AnyHttpUrl | None = None
    timezone: Timezone | None = None
    status: Status | None = None
    rights_attested: Literal[True] | None = None
    approval_policy: ApprovalPolicy | None = None


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    company: str | None
    website: str | None
    timezone: str | None
    status: str
    rights_attested_at: datetime | None
    approval_policy: ApprovalPolicy
    created_at: datetime
    updated_at: datetime


class Person(BaseModel):
    id: uuid.UUID  # of the membership
    name: str


class Colleague(Person):
    role: str


class People(BaseModel):
    items: list[Colleague]


class ClientPage(BaseModel):
    items: list[ClientOut]
    next_cursor: str | None


class Team(Input):
    member_ids: Annotated[set[uuid.UUID], Field(max_length=500)]


@router.get("")
def list_clients(ctx: Member, status: Status | None = None, cursor: str | None = None,
                 limit: Annotated[int, Query(ge=1, le=100)] = 50) -> ClientPage:
    """Archived clients appear only when asked for."""
    rows = service.clients(ctx, limit + 1, after(cursor), status)
    page = rows[:limit]
    return ClientPage(items=[ClientOut.model_validate(c) for c in page],
                      next_cursor=marker(page[-1].name, page[-1].id) if len(rows) > limit else None)


@router.post("", status_code=201)
def create_client(body: NewClient, ctx: Create) -> ClientOut:
    return ClientOut.model_validate(service.create(ctx, body.model_dump(mode="json")))


@router.get("/{client_id}")
def get_client(client_id: uuid.UUID, ctx: Member) -> ClientOut:
    return ClientOut.model_validate(service.get(ctx, client_id))


@router.patch("/{client_id}")
def change_client(client_id: uuid.UUID, body: ClientPatch, ctx: Manage) -> ClientOut:
    values = body.model_dump(mode="json", exclude_unset=True)
    for required in ("name", "status", "approval_policy"):
        if values.get(required, "") is None:
            del values[required]
    return ClientOut.model_validate(service.change(ctx, client_id, values))


@router.get("/{client_id}/people")
def list_people(client_id: uuid.UUID, ctx: Work) -> People:
    """Who can be given work for this client: the agency's own people who can open it."""
    return People(items=[Colleague(**p) for p in service.staff(ctx, client_id)])


@router.get("/{client_id}/team")
def get_team(client_id: uuid.UUID, ctx: Manage) -> Team:
    return Team(member_ids=service.team(ctx, client_id))


@router.put("/{client_id}/team")
def set_team(client_id: uuid.UUID, body: Team, ctx: Manage) -> Team:
    service.set_team(ctx, client_id, body.member_ids)
    return body
