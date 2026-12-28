from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.config import get_settings
from app.core.context import Context
from app.modules.drive import google, service
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input

router = APIRouter(prefix="/orgs/{org_id}", tags=["google drive"])
Make = Annotated[Context, Depends(require("sources.create"))]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]
FileId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,200}$")]


class DriveStatus(BaseModel):
    configured: bool  # false: whoever runs this server has to register ClipForge with Google first
    email: str | None  # the Google account that you use here
    test_mode: bool


class DriveStart(Input):
    switch: bool = False  # sign in with another Google account


class DriveAddress(BaseModel):
    url: str


class DriveReturn(Input):
    state: Text
    code: Text


class DriveWindow(BaseModel):
    """For Google's own window, in which people pick files."""
    model_config = ConfigDict(from_attributes=True)
    project_id: uuid.UUID
    project: str
    back: str
    email: str
    token: str
    key: str
    app_id: str
    script: str
    kinds: list[str]


class DriveFiles(Input):
    file_ids: Annotated[list[FileId], Field(min_length=1, max_length=50)]


class DriveRefused(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: str
    why: str


class DriveAdded(BaseModel):
    source_ids: list[uuid.UUID]
    refused: list[DriveRefused]


@router.get("/drive")
def get_drive(ctx: Make) -> DriveStatus:
    return DriveStatus(configured=google.configured(), email=service.status(ctx),
                       test_mode=bool(get_settings().platforms_test_url))


@router.delete("/drive", status_code=204)
def disconnect_drive(ctx: Make) -> None:
    """Forget your Google account here. Files that wait to be copied can then not be copied."""
    service.disconnect(ctx)


@router.post("/projects/{project_id}/drive")
def open_drive(project_id: uuid.UUID, body: DriveStart, ctx: Make) -> DriveAddress:
    """Send the browser to `url`: Google's sign-in, or our page /drive when you are signed in there already."""
    return DriveAddress(url=service.start(ctx, project_id, body.switch))


@router.post("/drive/finish")
def finish_drive_sign_in(body: DriveReturn, ctx: Make) -> DriveWindow:
    return DriveWindow.model_validate(service.window(ctx, service.finish(ctx, body.state, body.code)))


@router.get("/projects/{project_id}/drive")
def get_drive_window(project_id: uuid.UUID, ctx: Make) -> DriveWindow:
    """`drive_sign_in` when Google wants you to sign in again."""
    return DriveWindow.model_validate(service.window(ctx, project_id))


@router.post("/projects/{project_id}/drive/files", status_code=201)
def add_drive_files(project_id: uuid.UUID, body: DriveFiles, ctx: Make) -> DriveAdded:
    added, refused = service.add(ctx, project_id, body.file_ids)
    return DriveAdded(source_ids=[v.id for v in added], refused=[DriveRefused.model_validate(r) for r in refused])
