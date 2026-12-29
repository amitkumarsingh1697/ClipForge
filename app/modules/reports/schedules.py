"""Reports that make themselves: for the last whole week each Monday, or for the last month on its first day.

A report is sent on its own only when somebody asked for that, and only when it is complete. When a number is missing or
nothing was posted, it waits for a person instead.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update

from app.config import get_settings
from app.core.context import Context
from app.core.errors import ApiError
from app.core.mail import NotSent, require_mail, send_mail
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.audit.service import record
from app.modules.clients import service as clients
from app.modules.clients.models import Client
from app.modules.notifications import service as notifications
from app.modules.reports import service
from app.modules.reports.models import Report, ReportLink, ReportSchedule
from app.modules.workspaces.models import Organization

log = logging.getLogger(__name__)
AT = time(8)  # on the client's clock
MOST, MOST_PEOPLE = 20, 10  # schedules of a client, people who get one report
LINK_DAYS, TRIES, SENDING_FOR = 90, 5, timedelta(minutes=10)


@dataclass(frozen=True)
class _ClipForge:
    """In the activity log, for what no person did."""
    user_id: None = None
    user_label: str = "ClipForge"
    ip: None = None


def next_time(every: str, zone: ZoneInfo, now: datetime) -> datetime:
    """The next Monday, or first day of a month, at eight."""
    day = now.astimezone(zone).date()
    while True:
        at = datetime.combine(day, AT, zone)
        if at > now and (day.weekday() == 0 if every == "week" else day.day == 1):
            return at.astimezone(UTC)
        day += timedelta(days=1)


def period(every: str, today: date) -> tuple[date, date]:
    """The last whole week from Monday, or the last whole month."""
    if every == "week":
        first = today - timedelta(days=today.weekday() + 7)
        return first, first + timedelta(days=6)
    last = today.replace(day=1) - timedelta(days=1)
    return last.replace(day=1), last


def _zone(s: TenantSession, client: Client) -> ZoneInfo:
    return ZoneInfo(client.timezone or s.scalar(select(Organization.timezone)))


# ---------------------------------------------------------------- the agency's side
def _load(s: TenantSession, ctx: Context, schedule_id: uuid.UUID) -> ReportSchedule:
    row = s.scalar(select(ReportSchedule).where(ReportSchedule.id == schedule_id, ReportSchedule.client_id.in_(clients.visible_ids(ctx)))
                   .with_for_update())
    if row is None:
        raise ApiError(404, "not_found", "This schedule was not found.")
    return row


def listing(ctx: Context, client_id: uuid.UUID | None) -> list[ReportSchedule]:
    q = select(ReportSchedule).where(ReportSchedule.client_id.in_(clients.visible_ids(ctx)))
    if client_id:
        q = q.where(ReportSchedule.client_id == client_id)
    with ctx.session() as s:
        return list(s.scalars(q.order_by(ReportSchedule.created_at, ReportSchedule.id).limit(500)))


def _check(row: ReportSchedule) -> None:
    if len({p["email"].lower() for p in row.recipients}) < len(row.recipients):
        raise ApiError(422, "invalid", "Somebody is in the list twice.", fields={"recipients": "has somebody twice"})
    if row.send and row.active:
        require_mail()
        if not row.recipients:
            raise ApiError(422, "invalid", "Say who gets the report.", fields={"recipients": "is empty"})


def create(ctx: Context, client_id: uuid.UUID, values: dict[str, Any]) -> ReportSchedule:
    with ctx.session() as s:
        client = clients.load(s, ctx, client_id, lock=True)
        if client.status == "archived":
            raise ApiError(409, "wrong_state", "This client is archived.")
        if s.scalar(select(func.count()).select_from(ReportSchedule).where(ReportSchedule.client_id == client_id)) >= MOST:
            raise ApiError(409, "limit", f"A client can have {MOST} schedules. Delete one first.")
        service.check_choice(s, client_id, values.get("campaign_id"), values.get("brand_id"))
        row = ReportSchedule(id=uuid.uuid4(), client_id=client_id, created_by=ctx.user_id, active=True,
                             next_at=next_time(values["every"], _zone(s, client), datetime.now(UTC)), **values)
        _check(row)
        s.add(row)
        record(s, ctx, "report_schedule.created", "report_schedule", row.id, client_id=client_id, title=row.title)
        s.flush()
        s.refresh(row)
        return row


def change(ctx: Context, schedule_id: uuid.UUID, values: dict[str, Any]) -> ReportSchedule:
    with ctx.session() as s:
        row = _load(s, ctx, schedule_id)
        client = clients.load(s, ctx, row.client_id)
        again = values.get("active") and not row.active
        if again and client.status == "archived":
            raise ApiError(409, "wrong_state", "This client is archived.")
        service.check_choice(s, row.client_id, values.get("campaign_id"), values.get("brand_id"))
        if again or values.get("every", row.every) != row.every:  # what was missed in a pause is not made up for
            row.next_at = next_time(values.get("every", row.every), _zone(s, client), datetime.now(UTC))
        for k, v in values.items():
            setattr(row, k, v)
        _check(row)
        record(s, ctx, "report_schedule.changed", "report_schedule", row.id, client_id=row.client_id, title=row.title)
        return row


def remove(ctx: Context, schedule_id: uuid.UUID) -> None:
    """The reports it made stay."""
    with ctx.session() as s:
        row = _load(s, ctx, schedule_id)
        record(s, ctx, "report_schedule.deleted", "report_schedule", row.id, client_id=row.client_id, title=row.title)
        s.delete(row)


# ---------------------------------------------------------------- the courier's side
def _tell(s: TenantSession, row: ReportSchedule, event: str, words: str, path: str, kind: str = "report_ready", why: str | None = None) -> None:
    """Whoever made the schedule. When they are gone, everyone who sends reports to this client."""
    there = {member.user_id for member, _ in clients.people(s, row.client_id)}
    who = {row.created_by} if row.created_by in there else "reports.send"
    notifications.tell(s, None, event, row.client_id, words, path, (kind, who), excerpt=why)


def make_due() -> int:
    """One round. After a long break only the newest report is made, not all that were missed."""
    done = 0
    for org_id in workspaces_from("system_orgs_with_report_schedules_due"):
        while _make_one(org_id):
            done += 1
    return done


def _make_one(org_id: uuid.UUID) -> bool:
    with tenant_session(org_id) as s:
        row = s.scalar(select(ReportSchedule).where(ReportSchedule.active, ReportSchedule.next_at <= func.now())
                       .order_by(ReportSchedule.next_at).limit(1).with_for_update(skip_locked=True))
        if row is None:
            return False
        client = s.get(Client, row.client_id)
        zone = _zone(s, client)
        now = datetime.now(UTC)
        row.next_at = next_time(row.every, zone, now)
        if client.status == "archived" or s.scalar(select(Organization.deleted_at)) is not None:
            row.active = False
            return True
        first, last = period(row.every, now.astimezone(zone).date())
        if s.scalar(select(Report.id).where(Report.schedule_id == row.id, Report.first_day == first)):
            return True
        report = Report(id=uuid.uuid4(), client_id=row.client_id, brand_id=row.brand_id or service.look(s, row.client_id, row.campaign_id),
                        campaign_id=row.campaign_id, platform=row.platform, title=row.title, note=row.note, first_day=first, last_day=last,
                        timezone=zone.key, created_by=row.created_by, schedule_id=row.id)
        if service.too_many(s, report):
            _tell(s, row, f"report:{row.id}:{first}", f"“{row.title}” for {client.name} was not made", "reports",
                  why=f"There are more than {service.MOST_POSTS} posts in this time. Make one report for each platform or campaign.")
            return True
        s.add(report)
        record(s, _ClipForge(), "report.created", "report", report.id, client_id=row.client_id, title=row.title)
        return True


def ready(s: TenantSession, report: Report) -> None:
    """Its numbers are there. In the transaction that says so."""
    row = s.get(ReportSchedule, report.schedule_id)
    if row is None:
        return
    client = s.scalar(select(Client.name).where(Client.id == row.client_id))
    posts, name = report.data["posts"], f"“{report.title}” for {client}"
    missing = sum(p["missing"] is not None for p in posts)
    why = ("Nothing was posted in this time." if not posts else
           f"The numbers of {missing} of {len(posts)} posts are missing." if missing else
           "This server can't send email yet." if not get_settings().mail_url else None)
    event, path = f"report:{report.id}", f"reports/{report.id}"
    if not row.send or why:
        words = f"{name} is ready for you" if not row.send else f"{name} was not sent. Read it first"
        _tell(s, row, event, words, path, why=why)
        return
    now = datetime.now(UTC)
    for person in row.recipients:
        s.add(ReportLink(client_id=row.client_id, report_id=report.id, name=person["name"], email=person["email"], created_by=row.created_by,
                         token_hash=service.new_token(s.org_id)[1],  # another one is made when the email leaves: only that email has it
                         expires_at=now + timedelta(days=LINK_DAYS), mail="due", mail_at=now))
        record(s, _ClipForge(), "report.sent", "report", report.id, client_id=row.client_id, title=report.title, to=person["email"])
    report.sent_at = now
    _tell(s, row, event, f"{name} was sent to {', '.join(p['name'] for p in row.recipients)}", path, kind="report_sent")


def mail_due() -> int:
    s = get_settings()
    if not (s.mail_url and s.mail_from and s.public_url):
        return 0
    n = 0
    for org_id in workspaces_from("system_orgs_with_report_mails_due"):
        while _mail_one(org_id):
            n += 1
    return n


def _mail_one(org_id: uuid.UUID) -> bool:
    """It is marked before it leaves. If this process dies in between, nobody can say whether it did, and a person decides."""
    now = datetime.now(UTC)
    with tenant_session(org_id) as s:
        link = s.scalar(select(ReportLink).where(ReportLink.mail.in_(("due", "sending")), ReportLink.mail_at <= now)
                        .order_by(ReportLink.mail_at).limit(1).with_for_update(skip_locked=True))
        if link is None:
            return False
        if link.mail == "sending":
            _give_up(s, link, "unknown")
            return True
        if link.revoked_at or s.scalar(select(Organization.deleted_at)) is not None:
            link.mail = "failed"
            return True
        token, link.token_hash = service.new_token(org_id)
        link.mail, link.mail_at, link.mail_tries = "sending", now + SENDING_FOR, link.mail_tries + 1
        report = s.get(Report, link.report_id)
        agency = s.scalars(select(Organization.name)).one()
        mail = service.letter(agency, report.title, link.name, link.email, None, service.address(token), LINK_DAYS)
        link_id, tries = link.id, link.mail_tries
    result, wait = "sent", timedelta(0)
    try:
        send_mail(mail.to, mail.subject, mail.body)
    except NotSent as e:
        result, wait = ("failed" if tries >= TRIES else "due"), timedelta(minutes=2 ** tries)
        log.warning("a report was not sent (attempt %d): %s", tries, e)
    except Exception:
        result = "unknown"
        log.exception("a report may or may not have been sent")
    with tenant_session(org_id) as s:
        if result in ("failed", "unknown"):
            if link := s.scalar(select(ReportLink).where(ReportLink.id == link_id).with_for_update()):
                _give_up(s, link, result)
        else:
            s.execute(update(ReportLink).where(ReportLink.id == link_id).values(mail=result, mail_at=datetime.now(UTC) + wait))
    return True


def _give_up(s: TenantSession, link: ReportLink, result: str) -> None:
    link.mail = result
    report = s.get(Report, link.report_id)
    schedule = s.get(ReportSchedule, report.schedule_id) if report.schedule_id else None
    if schedule:
        words = f"“{report.title}” did not reach {link.name}" if result == "failed" else f"Nobody knows if “{report.title}” reached {link.name}"
        _tell(s, schedule, f"report-mail:{link.id}", words, f"reports/{report.id}", why="Open the report and send it again.")
