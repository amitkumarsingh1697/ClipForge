from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.context import Context
from app.modules.uploads import service
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input

router = APIRouter(prefix="/orgs/{org_id}/uploads", tags=["uploads"])
AddSources = Annotated[Context, Depends(require("sources.create"))]


class NewUpload(Input):
    client_id: uuid.UUID
    name: Annotated[str, StringConstraints(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f/\\]+$")]
    bytes: Annotated[int, Field(gt=0)]


class UploadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    client_id: uuid.UUID
    name: str
    bytes: int
    part_bytes: int
    part_count: int
    status: str
    expires_at: datetime


class UploadStatus(UploadOut):
    parts_received: list[int]


class PartNumbers(Input):
    numbers: Annotated[list[int], Field(min_length=1, max_length=100)]


class PartLink(BaseModel):
    number: int
    url: str


class PartLinks(BaseModel):
    items: list[PartLink]


@router.post("", status_code=201)
def start_upload(body: NewUpload, ctx: AddSources) -> UploadOut:
    return UploadOut.model_validate(service.start(ctx, body.client_id, body.name, body.bytes))


@router.get("/{upload_id}")
def upload_status(upload_id: uuid.UUID, ctx: AddSources) -> UploadStatus:
    """After a broken connection: send only the parts that are not in `parts_received`."""
    upload, received = service.status(ctx, upload_id)
    return UploadStatus(**UploadOut.model_validate(upload).model_dump(), parts_received=received)


@router.post("/{upload_id}/parts")
def sign_parts(upload_id: uuid.UUID, body: PartNumbers, ctx: AddSources) -> PartLinks:
    """PUT part n (bytes (n-1)*part_bytes onwards) to its link within an hour."""
    links = service.sign(ctx, upload_id, body.numbers)
    return PartLinks(items=[PartLink(number=n, url=u) for n, u in links.items()])


@router.post("/{upload_id}/complete")
def complete_upload(upload_id: uuid.UUID, ctx: AddSources) -> UploadOut:
    return UploadOut.model_validate(service.complete(ctx, upload_id))


@router.delete("/{upload_id}", status_code=204)
def cancel_upload(upload_id: uuid.UUID, ctx: AddSources) -> None:
    service.cancel(ctx, upload_id)
