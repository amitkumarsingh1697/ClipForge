from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints


def _no_link(v: str) -> str:
    # These names go into emails to people who may not know the sender
    if "://" in v or "www." in v.lower():
        raise ValueError("must not contain a link")
    return v


def _timezone(v: str) -> str:
    if v not in available_timezones():
        raise ValueError("unknown time zone")
    return v


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80,
                                        pattern=r"^[^\x00-\x1f]*$"), AfterValidator(_no_link)]
Timezone = Annotated[str, AfterValidator(_timezone)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class NewWorkspace(Input):
    name: Name
    timezone: Timezone = "Asia/Kolkata"


class WorkspacePatch(Input):
    name: Name | None = None
    timezone: Timezone | None = None
    retention_days: Annotated[int, Field(ge=1, le=3650)] | None = None


class WorkspaceItem(Output):
    id: uuid.UUID
    name: str
    slug: str


class WorkspaceList(BaseModel):
    items: list[WorkspaceItem]


class Me(BaseModel):
    membership_id: uuid.UUID
    role: str
    permissions: list[str]
    all_clients: bool
    is_external: bool


class WorkspaceOut(WorkspaceItem):
    timezone: str
    logo_url: str | None
    retention_days: int
    created_at: datetime
    plan_state: Literal["ok", "trial", "past_due", "paused"]
    plan_until: datetime | None
    me: Me


class RoleOut(Output):
    id: uuid.UUID
    key: str
    name: str
    permissions: list[str]
    all_clients: bool
    is_external: bool
    is_system: bool


class RoleList(BaseModel):
    items: list[RoleOut]


class NewRole(Input):
    name: Name
    permissions: set[str]
    all_clients: bool = False
    is_external: bool = False


class RolePatch(Input):
    name: Name | None = None
    permissions: set[str] | None = None
    all_clients: bool | None = None


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    email: str
    role_id: uuid.UUID
    role: str
    status: str
    client_ids: list[uuid.UUID]
    created_at: datetime


class MemberList(BaseModel):
    items: list[MemberOut]


class MemberPatch(Input):
    role_id: uuid.UUID | None = None
    status: Literal["active", "suspended"] | None = None


class NewInvitation(Input):
    email: EmailStr
    role_id: uuid.UUID
    client_ids: Annotated[list[uuid.UUID], Field(max_length=500)] = []


class InvitationOut(Output):
    id: uuid.UUID
    email: str
    role_id: uuid.UUID
    client_ids: list[uuid.UUID]
    created_at: datetime
    expires_at: datetime


class InvitationList(BaseModel):
    items: list[InvitationOut]


class AcceptInvitation(Input):
    token: Annotated[str, Field(min_length=20, max_length=200)]
