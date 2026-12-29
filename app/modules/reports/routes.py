from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Response
from pydantic import BaseModel, EmailStr, Field, StringConstraints

from app.core import storage
from app.core.context import Context
from app.core.mail import send_later
from app.core.paging import after, marker
from app.modules.identity.deps import From
from app.modules.reports import pdf, schedules, service
from app.modules.reports.models import Report, ReportLink
from app.modules.reports.numbers import COUNTS
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input, Name, Output

router = APIRouter(tags=["reports"])
ORG = "/orgs/{org_id}"
See = Annotated[Context, Depends(require("reports.view"))]
Send = Annotated[Context, Depends(require("reports.send"))]
Platform = Literal["youtube", "instagram", "facebook", "tiktok"]
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
PDF = {200: {"content": {"application/pdf": {}}}}
CSV = {200: {"content": {"text/csv": {}}}}


class NewReport(Input):
    client_id: uuid.UUID
    first_day: date
    last_day: date  # both days belong to it, in the client's time zone
    title: Name
    note: Words | None = None
    brand_id: uuid.UUID | None = None  # whose look it has. Left out: the campaign's or the client's first brand
    campaign_id: uuid.UUID | None = None
    platform: Platform | None = None


class ReportItem(Output):
    id: uuid.UUID
    client_id: uuid.UUID
    title: str
    first_day: date
    last_day: date
    platform: Platform | None
    status: Literal["collecting", "ready"]
    sent_at: datetime | None
    created_at: datetime


class ReportList(BaseModel):
    items: list[ReportItem]
    next_cursor: str | None


class ReportPost(BaseModel):
    """A number is null when the platform did not give it. `missing` says why there is none at all."""
    id: uuid.UUID
    title: str
    platform: Platform
    account: str
    published_at: datetime
    link: str | None
    views: int | None
    likes: int | None
    comments: int | None
    shares: int | None
    saves: int | None
    avg_watch_s: float | None
    avg_view_pct: float | None = None  # reports from before this was asked don't have it
    missing: str | None


class Total(BaseModel):
    value: int | None  # null: no platform gave it
    known: int  # from how many posts


class Totals(BaseModel):
    posts: int
    views: Total
    likes: Total
    comments: Total
    shares: Total
    saves: Total


class PlatformTotals(Totals):
    platform: Platform


class ReportPage(BaseModel):
    title: str
    note: str | None
    client: str
    agency: str
    agency_logo_url: str | None
    brand_logo_url: str | None
    color: str
    campaign: str | None
    platform: Platform | None
    first_day: date
    last_day: date
    timezone: str
    status: Literal["collecting", "ready"]
    captured_at: datetime | None  # when the platforms were asked
    totals: Totals | None  # null with more than one platform: their rules don't allow adding them up
    platforms: list[PlatformTotals]
    posts: list[ReportPost]


class ReportLinkOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    status: Literal["open", "expired", "revoked"]
    mail: Literal["due", "sending", "sent", "failed", "unknown"] | None  # null: a person sent it
    opened_at: datetime | None
    expires_at: datetime
    created_at: datetime


class ReportOut(ReportItem):
    page: ReportPage


class ReportLinks(BaseModel):
    items: list[ReportLinkOut]


class SendReport(Input):
    name: Name
    email: EmailStr
    message: Words | None = None
    days: Annotated[int, Field(ge=1, le=365)] = 90


class Recipient(Input):
    name: Name
    email: EmailStr


class SchedulePatch(Input):
    """Left out: it stays as it is. Null empties the first four, and changes nothing in the others."""
    brand_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None
    platform: Platform | None = None
    note: Words | None = None
    every: Literal["week", "month"] | None = None
    title: Name | None = None
    send: bool | None = None
    recipients: Annotated[list[Recipient], Field(max_length=schedules.MOST_PEOPLE)] | None = None
    active: bool | None = None


class NewSchedule(Input):
    client_id: uuid.UUID
    every: Literal["week", "month"]
    title: Name
    note: Words | None = None
    brand_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None
    platform: Platform | None = None
    send: bool = False  # true: goes to the recipients by itself, when no number is missing
    recipients: Annotated[list[Recipient], Field(max_length=schedules.MOST_PEOPLE)] = []


class ScheduleOut(Output):
    id: uuid.UUID
    client_id: uuid.UUID
    brand_id: uuid.UUID | None
    campaign_id: uuid.UUID | None
    platform: Platform | None
    every: Literal["week", "month"]
    title: str
    note: str | None
    send: bool
    recipients: list[Recipient]
    active: bool
    next_at: datetime  # when active


class Schedules(BaseModel):
    items: list[ScheduleOut]


class ReportSent(BaseModel):
    link: ReportLinkOut
    url: str  # shown once: only its hash is stored


def _totals(posts: list[dict]) -> dict:
    return {"posts": len(posts)} | {k: Total(value=n, known=known) for k in COUNTS for n, known in [service.total(posts, k)]}


def _page(p: service.Page) -> ReportPage:
    r, names = p.report, dict.fromkeys(x["platform"] for x in p.posts)
    return ReportPage(
        title=r.title, note=r.note, client=p.client, agency=p.agency, color=p.color, campaign=p.campaign, platform=r.platform,
        agency_logo_url=p.agency_logo and storage.link(p.agency_logo, "image/png"),
        brand_logo_url=p.brand_logo and storage.link(p.brand_logo, "image/png"), first_day=r.first_day, last_day=r.last_day,
        timezone=r.timezone, status=r.status, captured_at=r.captured_at, posts=p.posts,
        totals=Totals(**_totals(p.posts)) if len(names) < 2 else None,
        platforms=[PlatformTotals(platform=k, **_totals([x for x in p.posts if x["platform"] == k])) for k in names])


def _link(x: ReportLink) -> ReportLinkOut:
    status = "revoked" if x.revoked_at else "expired" if x.expires_at < service._now() else "open"
    return ReportLinkOut(id=x.id, name=x.name, email=x.email, status=status, mail=x.mail, opened_at=x.opened_at, expires_at=x.expires_at,
                         created_at=x.created_at)


def _file(r: Report, content: bytes, kind: str, ending: str) -> Response:
    name = re.sub(r"[^\w .()-]", "_", r.title, flags=re.ASCII)[:80].strip() or "report"
    return Response(content, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}.{ending}"'})


def _pdf(p: service.Page) -> Response:
    return _file(p.report, pdf.draw(p), "application/pdf", "pdf")


def _csv(p: service.Page) -> Response:
    return _file(p.report, service.as_csv(p), "text/csv; charset=utf-8", "csv")


# ---------------------------------------------------------------- the agency's side
@router.get(ORG + "/reports")
def list_reports(ctx: See, client_id: uuid.UUID | None = None, cursor: str | None = None,
                 limit: Annotated[int, Query(ge=1, le=100)] = 50) -> ReportList:
    rows = service.listing(ctx, limit + 1, after(cursor, datetime), client_id)
    return ReportList(items=[ReportItem.model_validate(r) for r in rows[:limit]],
                      next_cursor=marker(rows[limit - 1].created_at, rows[limit - 1].id) if len(rows) > limit else None)


@router.post(ORG + "/reports", status_code=201)
def create_report(body: NewReport, ctx: Send) -> ReportItem:
    """Its numbers are asked from the platforms next. `status` is `ready` when they are there, usually within seconds."""
    return ReportItem.model_validate(service.create(
        ctx, body.client_id, body.first_day, body.last_day, body.model_dump(exclude={"client_id", "first_day", "last_day"})))


@router.get(ORG + "/reports/{report_id}")
def get_report(report_id: uuid.UUID, ctx: See) -> ReportOut:
    p = service.page(ctx, report_id)
    return ReportOut(**ReportItem.model_validate(p.report).model_dump(), page=_page(p))


@router.delete(ORG + "/reports/{report_id}", status_code=204)
def delete_report(report_id: uuid.UUID, ctx: Send) -> None:
    service.remove(ctx, report_id)


@router.get(ORG + "/reports/{report_id}/pdf", response_class=Response, responses=PDF)
def get_report_pdf(report_id: uuid.UUID, ctx: See) -> Response:
    return _pdf(service.finished(service.page(ctx, report_id)))


@router.get(ORG + "/reports/{report_id}/csv", response_class=Response, responses=CSV)
def get_report_csv(report_id: uuid.UUID, ctx: See) -> Response:
    return _csv(service.finished(service.page(ctx, report_id)))


@router.get(ORG + "/reports/{report_id}/links")
def list_report_links(report_id: uuid.UUID, ctx: Send) -> ReportLinks:
    return ReportLinks(items=[_link(x) for x in service.links(ctx, report_id)])


@router.post(ORG + "/reports/{report_id}/links", status_code=201)
def send_report(report_id: uuid.UUID, body: SendReport, ctx: Send, tasks: BackgroundTasks) -> ReportSent:
    """Emails a link, and returns it once so that it can also be sent another way."""
    link, url, mail = service.send(ctx, report_id, body.name, body.email, body.message, body.days)
    tasks.add_task(send_later, mail.to, mail.subject, mail.body)
    return ReportSent(link=_link(link), url=url)


@router.delete(ORG + "/report-links/{report_link_id}", status_code=204)
def revoke_report_link(report_link_id: uuid.UUID, ctx: Send) -> None:
    service.revoke(ctx, report_link_id)


@router.get(ORG + "/report-schedules")
def list_schedules(ctx: Send, client_id: uuid.UUID | None = None) -> Schedules:
    return Schedules(items=[ScheduleOut.model_validate(x) for x in schedules.listing(ctx, client_id)])


@router.post(ORG + "/report-schedules", status_code=201)
def create_schedule(body: NewSchedule, ctx: Send) -> ScheduleOut:
    """The first report comes at 8:00 on the client's clock, next Monday or on the first of the next month."""
    return ScheduleOut.model_validate(schedules.create(ctx, body.client_id, body.model_dump(exclude={"client_id"})))


@router.patch(ORG + "/report-schedules/{report_schedule_id}")
def change_schedule(report_schedule_id: uuid.UUID, body: SchedulePatch, ctx: Send) -> ScheduleOut:
    values = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in ("brand_id", "campaign_id", "platform", "note")}
    return ScheduleOut.model_validate(schedules.change(ctx, report_schedule_id, values))


@router.delete(ORG + "/report-schedules/{report_schedule_id}", status_code=204)
def delete_schedule(report_schedule_id: uuid.UUID, ctx: Send) -> None:
    """Reports that it made stay."""
    schedules.remove(ctx, report_schedule_id)


# ---------------------------------------------------------------- the client's side
def _with_link(visitor: From, x_report_link: Annotated[str, Header(max_length=200)] = "") -> service.Page:
    # The secret comes in a header, so that it is in no address and no log
    return service.with_link(x_report_link, visitor.ip)


Guest = Annotated[service.Page, Depends(_with_link)]


@router.get("/report")
def open_report(p: Guest) -> ReportPage:
    return _page(p)


@router.get("/report/pdf", response_class=Response, responses=PDF)
def open_report_pdf(p: Guest) -> Response:
    return _pdf(p)


@router.get("/report/csv", response_class=Response, responses=CSV)
def open_report_csv(p: Guest) -> Response:
    return _csv(p)
