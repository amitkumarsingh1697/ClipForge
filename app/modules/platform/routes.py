from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.core.errors import ApiError
from app.modules.identity.deps import SignedInUser
from app.modules.identity.service import Identity
from app.modules.platform import service

router = APIRouter(prefix="/admin", tags=["platform"])


def administrator(who: SignedInUser) -> Identity:
    if not who.user.is_platform_admin:
        raise ApiError(404, "not_found", "This address doesn't exist.")
    return who


Admin = Annotated[Identity, Depends(administrator)]
PageNumber = Annotated[int, Query(ge=0, le=10_000)]
Search = Annotated[str, Query(max_length=200)]


class Code(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


class Working(BaseModel):
    name: str
    ok: int
    failed: int
    ms: int | None = None


class PlanCount(BaseModel):
    name: str
    workspaces: int


class Queue(BaseModel):
    waiting: int
    running: int
    oldest: datetime | None


class JobCount(BaseModel):
    kind: str
    ok: int
    failed: int


class Process(BaseModel):
    name: str
    kind: Literal["worker", "courier", "live"]
    started_at: datetime
    seen_at: datetime
    alive: bool


class SwitchOut(BaseModel):
    id: Literal["registration", "processing", "publishing"]
    is_on: bool
    changed_at: datetime | None


class AdminOverview(BaseModel):
    workspaces: int
    new_workspaces: int
    people: int
    active_people: int
    storage_bytes: int
    processed_minutes: float
    plans: list[PlanCount]
    monthly: int
    queue: Queue
    jobs: list[JobCount]
    posts: list[Working]
    late_posts: int
    accounts: list[Working]
    ai: list[Working]
    processes: list[Process]
    switches: list[SwitchOut]
    database: str
    database_bytes: int


class AdminWorkspace(BaseModel):
    id: uuid.UUID
    name: str
    plan: str
    created_at: datetime
    deleted_at: datetime | None
    owners: list[str]
    people: int
    clients: int
    minutes: float
    storage_bytes: int
    paid: int
    failed_jobs: int


class AdminWorkspaces(BaseModel):
    items: list[AdminWorkspace]
    more: bool


class AdminPerson(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    created_at: datetime
    confirmed: bool
    blocked_at: datetime | None
    is_admin: bool
    seen_at: datetime | None
    workspaces: list[str]


class AdminPeople(BaseModel):
    items: list[AdminPerson]
    more: bool


class AdminSubscription(BaseModel):
    id: uuid.UUID
    workspace: str
    plan: str
    provider: str
    external_id: str
    status: str
    total: int
    current_end: datetime | None
    past_due_since: datetime | None
    cancel: str | None
    cancelled_at: datetime | None
    created_at: datetime
    refund: bool  # a payment arrived after it had ended


class AdminPaymentEvent(BaseModel):
    id: str
    provider: str
    kind: str
    external_id: str | None
    workspace: str | None
    received_at: datetime


class AdminPayments(BaseModel):
    items: list[AdminSubscription]
    more: bool
    events: list[AdminPaymentEvent]


class AdminJob(BaseModel):
    id: uuid.UUID
    workspace: str
    kind: str
    status: str
    error_code: str | None
    attempt: int
    worker: str | None
    created_at: datetime
    finished_at: datetime | None


class AdminJobs(BaseModel):
    items: list[AdminJob]
    more: bool


class AdminLogLine(BaseModel):
    id: int
    admin: str
    action: str
    subject: str
    occurred_at: datetime


class AdminLog(BaseModel):
    items: list[AdminLogLine]
    more: bool


class Block(BaseModel):
    blocked: bool


class Turn(BaseModel):
    is_on: bool


@router.post("/open", status_code=204)
def open_area(who: Admin, body: Code) -> None:
    service.open_area(who, body.code)


@router.get("/overview")
def overview(who: Admin) -> AdminOverview:
    return AdminOverview(**service.ask(who, "overview"))


@router.get("/workspaces")
def workspaces(who: Admin, q: Search = "", page: PageNumber = 0) -> AdminWorkspaces:
    return AdminWorkspaces(**service.page(who, "workspaces", page, q=q.strip()))


@router.get("/people")
def people(who: Admin, q: Search = "", page: PageNumber = 0) -> AdminPeople:
    return AdminPeople(**service.page(who, "people", page, q=q.strip()))


@router.put("/people/{person_id}/blocked", status_code=204)
def block(who: Admin, person_id: uuid.UUID, body: Block) -> None:
    if not service.ask(who, "block", person=person_id, block=body.blocked):
        raise ApiError(409, "not_possible", "This person is gone, or is an administrator.")


@router.get("/payments")
def payments(who: Admin, page: PageNumber = 0) -> AdminPayments:
    found = service.ask(who, "payments", skip=page * service.PAGE)
    subs = found["subscriptions"]
    return AdminPayments(items=subs[:service.PAGE], more=len(subs) > service.PAGE, events=found["events"])


@router.get("/jobs")
def jobs(who: Admin, page: PageNumber = 0) -> AdminJobs:
    return AdminJobs(**service.page(who, "jobs", page))


@router.get("/log")
def log(who: Admin, page: PageNumber = 0) -> AdminLog:
    return AdminLog(**service.page(who, "log", page))


@router.put("/switches/{switch_id}", status_code=204)
def switch(who: Admin, switch_id: Literal["registration", "processing", "publishing"], body: Turn) -> None:
    service.ask(who, "switch", which=switch_id, wanted=body.is_on)
