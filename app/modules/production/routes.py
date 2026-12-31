from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.core.context import Context
from app.modules.content.schemas import Step
from app.modules.production import jobs
from app.modules.workspaces.deps import require

router = APIRouter(prefix="/orgs/{org_id}/jobs", tags=["jobs"])
Maker = Annotated[Context, Depends(require("sources.create"))]
Status = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    client_id: uuid.UUID
    kind: Literal["ingest", "render", "live"]
    subject_id: uuid.UUID
    project_id: uuid.UUID | None
    title: str | None  # of the video or clip
    progress: list[Step]
    status: Status
    attempt: int
    cancel_requested: bool
    error_code: str | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


def _out(ctx: Context, found: list) -> list[JobOut]:
    about = jobs.subjects(ctx, found)
    for j in found:
        row = about.get(j.subject_id)
        j.project_id, j.title = (row.project_id, row.title) if row else (None, None)
        j.progress = (row.engine_meta.get("progress") or {}).get("stages") or [] if row else []
    return [JobOut.model_validate(j) for j in found]


class JobList(BaseModel):
    items: list[JobOut]


@router.get("")
def list_jobs(ctx: Maker, client_id: uuid.UUID | None = None, status: Status | None = None,
              limit: Annotated[int, Query(ge=1, le=100)] = 50) -> JobList:
    """The newest first. `subject_id` is the source of an ingest job and the clip of a render job."""
    return JobList(items=_out(ctx, jobs.listing(ctx, limit, client_id, status)))


@router.post("/{job_id}/cancel")
def cancel_job(job_id: uuid.UUID, ctx: Maker) -> JobOut:
    return _out(ctx, [jobs.cancel(ctx, job_id)])[0]


@router.post("/{job_id}/retry")
def retry_job(job_id: uuid.UUID, ctx: Maker) -> JobOut:
    return _out(ctx, [jobs.retry(ctx, job_id)])[0]
