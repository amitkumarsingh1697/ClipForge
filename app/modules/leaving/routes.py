from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from pydantic import BaseModel, ConfigDict

from app.config import get_settings
from app.core.context import Context
from app.core.mail import send_later
from app.modules.identity.deps import From, SignedInUser, clear_cookie
from app.modules.identity.schemas import Input, Password
from app.modules.leaving import service
from app.modules.workspaces.deps import require

router = APIRouter(tags=["leaving"])
Boss = Annotated[Context, Depends(require("org.delete"))]


class ExportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: Literal["waiting", "running", "ready", "failed"]
    files_done: int
    files_total: int | None
    bytes: int | None
    created_at: datetime
    expires_at: datetime | None


class ExportList(BaseModel):
    items: list[ExportOut]


class FileLink(BaseModel):
    url: str


class DeleteWorkspace(Input):
    name: str
    password: Password


class Deleted(BaseModel):
    erased_on: datetime


class DeletedWorkspace(BaseModel):
    id: uuid.UUID
    name: str
    erased_on: datetime


class DeletedWorkspaces(BaseModel):
    items: list[DeletedWorkspace]


class DeleteAccount(Input):
    password: Password


@router.get("/orgs/{org_id}/exports")
def list_exports(ctx: Boss) -> ExportList:
    return ExportList(items=[ExportOut.model_validate(x) for x in service.exports(ctx)])


@router.post("/orgs/{org_id}/exports", status_code=202)
def make_export(ctx: Boss) -> ExportList:
    """A ZIP with everything. It takes a while."""
    service.ask_for_export(ctx)
    return list_exports(ctx)


@router.post("/orgs/{org_id}/exports/{export_id}/link")
def get_export_link(export_id: uuid.UUID, ctx: Boss) -> FileLink:
    return FileLink(url=service.export_link(ctx, export_id))


@router.post("/orgs/{org_id}/deletion")
def delete_workspace(body: DeleteWorkspace, ctx: Boss, who: SignedInUser, tasks: BackgroundTasks) -> Deleted:
    """It is out of reach at once, and erased after 30 days."""
    gone, mails = service.delete_workspace(ctx, who, body.name, body.password, get_settings().public_url.rstrip("/"))
    for m in mails:
        tasks.add_task(send_later, m.to, m.subject, m.body)
    return Deleted(erased_on=gone)


@router.get("/me/deleted-workspaces")
def deleted_workspaces(who: SignedInUser) -> DeletedWorkspaces:
    return DeletedWorkspaces(items=[DeletedWorkspace(id=org.id, name=org.name, erased_on=at) for org, at in service.deleted(who)])


@router.post("/me/deleted-workspaces/{workspace_id}/restore", status_code=204)
def restore_workspace(workspace_id: uuid.UUID, who: SignedInUser, visitor: From) -> None:
    service.restore(who, visitor, workspace_id)


@router.post("/me/deletion", status_code=204)
def delete_account(body: DeleteAccount, who: SignedInUser, visitor: From, response: Response, tasks: BackgroundTasks) -> None:
    mail = service.delete_account(who, visitor, body.password)
    tasks.add_task(send_later, mail.to, mail.subject, mail.body)
    clear_cookie(response)
