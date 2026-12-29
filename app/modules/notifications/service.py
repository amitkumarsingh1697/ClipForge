"""Tells people what happened: in the app, and by email.

`tell` runs in the transaction of the event itself, so a message exists exactly when the event does. The emails are
sent afterwards by app/courier.py. They wait a minute, so that ten events in a row make one email, and what was read
in the app in the meantime is not sent at all.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.core.context import Context
from app.core.mail import NotSent, send_mail
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.audit.service import Actor
from app.modules.clients import service as clients
from app.modules.clients.models import ClientAssignment
from app.modules.identity import service as identity
from app.modules.notifications.models import Notification
from app.modules.workspaces.models import Membership, Organization, Role

log = logging.getLogger(__name__)
KEEP_DAYS, OLD_NEWS = 90, timedelta(days=1)
ATTEMPTS, SENDING_FOR = 5, timedelta(minutes=10)


@dataclass(frozen=True)
class Kind:
    app: bool | None  # the default; None: this kind doesn't come this way
    email: bool | None
    client: bool = False  # for people on the client's side


KINDS = {
    "review_asked": Kind(True, True),
    "reviewed": Kind(True, True),
    "client_answered": Kind(True, True),
    "mentioned": Kind(True, True),
    "commented": Kind(True, False),
    "assigned": Kind(True, True),
    "video_ready": Kind(None, False),  # the job itself is shown in the app
    "failed": Kind(None, True),
    "account_broken": Kind(True, True),
    "posted": Kind(True, False),
    "post_failed": Kind(True, True),
    "report_ready": Kind(True, True),
    "report_sent": Kind(True, False),
    "billing": Kind(True, True),
    "client_asked": Kind(True, True, client=True),
    "agency_wrote": Kind(True, True, client=True),
}
Who = Collection[uuid.UUID | None] | str  # members and users by id, or everyone with a permission


def person(label: str) -> str:
    """Without the email address."""
    return label.rsplit(" <", 1)[0]


def _wants(member: Membership, kind: str) -> tuple[bool, bool]:
    chosen, default = member.notice_choices.get(kind, {}), KINDS[kind]
    return (default.app is not None and chosen.get("app", default.app),
            default.email is not None and chosen.get("email", default.email))


def _line(words: str, length: int) -> str:
    words = " ".join(words.split())
    return words if len(words) <= length else words[:length - 1].rstrip() + "…"


def tell(s: TenantSession, by: Actor | None, event: str, client_id: uuid.UUID, words: str, path: str,
         *groups: tuple[str, Who], clip_id: uuid.UUID | None = None, excerpt: str | None = None,
         but: uuid.UUID | None = None) -> None:
    """Each person gets the first kind that fits them, and one event only once. Nobody is told what they did
    themselves, and nobody hears of a client that they can't open."""
    done = {by.user_id if by else None, but}
    rows = []
    people = clients.people(s, client_id)
    for kind, who in groups:
        for member, role in people:
            meant = who in role.permissions if isinstance(who, str) else member.id in who or member.user_id in who
            if not meant or member.user_id in done or role.is_external != KINDS[kind].client:
                continue
            done.add(member.user_id)
            app, email = _wants(member, kind)
            if app or email:
                rows.append({
                    "org_id": s.org_id, "client_id": client_id, "clip_id": clip_id, "membership_id": member.id,
                    "event_key": event, "kind": kind, "text": _line(words, 200), "path": path, "in_app": app,
                    "excerpt": _line(excerpt, 300) if excerpt else None, "email_status": "due" if email else None,
                    "email_after": datetime.now(UTC) + timedelta(seconds=get_settings().notice_delay_s) if email else None})
    if rows:
        s.flush()  # the clip or project may be new
        s.execute(insert(Notification).values(rows).on_conflict_do_nothing())


def tell_owners(s: TenantSession, event: str, words: str, path: str) -> None:
    """News about the plan and its payment, for everyone who can do something about it."""
    due = datetime.now(UTC) + timedelta(seconds=get_settings().notice_delay_s)
    rows = []
    for member, role in s.execute(select(Membership, Role).join(Role, Role.id == Membership.role_id)
                                  .where(Membership.status == "active")):
        app, email = _wants(member, "billing")
        if "billing.manage" in role.permissions and (app or email):
            rows.append({"org_id": s.org_id, "membership_id": member.id, "event_key": event, "kind": "billing", "text": _line(words, 200),
                         "path": path, "in_app": app, "email_status": "due" if email else None, "email_after": due if email else None})
    if rows:
        s.execute(insert(Notification).values(rows).on_conflict_do_nothing())


def given(s: TenantSession, by: Actor, member_id: uuid.UUID | None, client_id: uuid.UUID, what: str, path: str,
          clip_id: uuid.UUID | None = None) -> None:
    """Somebody was given work."""
    if member_id:
        tell(s, by, f"given:{uuid.uuid4()}", client_id, f"{person(by.user_label)} gave you {what}", path,
             ("assigned", [member_id]), clip_id=clip_id)


def over(s: TenantSession, *events: str) -> None:
    """What was asked needs no answer any more."""
    s.execute(update(Notification).where(Notification.event_key.in_(events), Notification.read_at.is_(None))
              .values(read_at=func.now()))


def forget(s: TenantSession, event: str) -> None:
    """So that the same event can be told again."""
    s.execute(delete(Notification).where(Notification.event_key == event))


# ---------------------------------------------------------------- in the app
def _mine(ctx: Context):
    return (Notification.membership_id == ctx.membership_id, Notification.in_app,
            Notification.client_id.is_(None) | Notification.client_id.in_(clients.visible_ids(ctx)))


def listing(ctx: Context, limit: int, after: tuple[datetime, uuid.UUID] | None) -> tuple[list[Notification], int]:
    """The newest first, and how many are not read."""
    q = select(Notification).where(*_mine(ctx))
    if after:
        made, last = after
        q = q.where((Notification.created_at < made) | (Notification.created_at == made) & (Notification.id < last))
    with ctx.session() as s:
        unread = s.scalar(select(func.count()).select_from(Notification).where(*_mine(ctx), Notification.read_at.is_(None)))
        return list(s.scalars(q.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit))), unread


def read(ctx: Context, ids: list[uuid.UUID] | None) -> None:
    """These, or all."""
    q = update(Notification).where(Notification.membership_id == ctx.membership_id, Notification.read_at.is_(None))
    with ctx.session() as s:
        s.execute((q if ids is None else q.where(Notification.id.in_(ids))).values(read_at=func.now())
                  .execution_options(synchronize_session=False))


def choices(ctx: Context) -> list[dict]:
    with ctx.session() as s:
        member = s.get(Membership, ctx.membership_id)
    out = []
    for name, kind in KINDS.items():
        if kind.client == ctx.is_external:
            app, email = _wants(member, name)
            out.append({"kind": name, "app": None if kind.app is None else app, "email": email})
    return out


def choose(ctx: Context, wanted: dict[str, tuple[bool | None, bool]]) -> None:
    """Only differences from the defaults are stored, so a better default reaches everyone who never chose."""
    with ctx.session() as s:
        member = s.scalars(select(Membership).where(Membership.id == ctx.membership_id).with_for_update()).one()
        stored = dict(member.notice_choices)
        for name, (app, email) in wanted.items():
            kind = KINDS[name]
            differs = {} if app is None or kind.app is None or app == kind.app else {"app": app}
            differs |= {} if email == kind.email else {"email": email}
            stored.pop(name, None)
            if differs:
                stored[name] = differs
        member.notice_choices = stored


# ---------------------------------------------------------------- by email
def send_due() -> int:
    """Sends what is due in every workspace. Several couriers may do this at the same time."""
    n = 0
    for org_id in workspaces_from("system_orgs_with_due_emails"):
        for _ in range(50):  # then the next workspace has its turn
            if not _send_one(org_id):
                break
            n += 1
    return n


def _send_one(org_id: uuid.UUID) -> bool:
    """Everything that is due for one person, in one email.

    It is marked before it is sent. If this process dies in between, nobody can say whether the email went out, and it
    is not sent again: an email that is missing can be found in the app, but a second one can't be taken back.
    """
    now = datetime.now(UTC)
    with tenant_session(org_id) as s:
        s.execute(update(Notification).where(Notification.email_status == "sending", Notification.email_after <= now)
                  .values(email_status="unknown"))
        first = s.scalar(select(Notification).where(Notification.email_status == "due", Notification.email_after <= now)
                         .order_by(Notification.email_after).limit(1).with_for_update(skip_locked=True))
        if first is None:
            return False
        rows = list(s.scalars(select(Notification).where(
            Notification.membership_id == first.membership_id, Notification.email_status == "due")
            .order_by(Notification.created_at, Notification.id).with_for_update(skip_locked=True)))
        org = s.scalars(select(Organization)).one()
        member, role = s.execute(select(Membership, Role).join(Role, Role.id == Membership.role_id)
                                 .where(Membership.id == first.membership_id)).one()
        sees = None if role.all_clients else set(s.scalars(select(ClientAssignment.client_id).where(
            ClientAssignment.membership_id == member.id)))
        wanted = [r for r in rows if r.read_at is None and r.created_at > now - OLD_NEWS and member.status == "active"
                  and org.deleted_at is None and (sees is None or r.client_id is None or r.client_id in sees)]
        for r in rows:
            r.email_status = "sending" if r in wanted else "skipped"
            r.email_attempts += r in wanted
            r.email_after = now + SENDING_FOR
        user = identity.people([member.user_id]).get(member.user_id)
        ids, attempts = [r.id for r in wanted], max((r.email_attempts for r in wanted), default=0)
        mail = _mail(org, wanted) if wanted else None
    if not mail or not user:
        return True
    result, wait = "sent", timedelta(0)
    try:
        send_mail(user.email, *mail)
    except NotSent as e:
        result, wait = ("failed" if attempts >= ATTEMPTS else "due"), timedelta(minutes=2 ** attempts)
        log.warning("a notification email was not sent (attempt %d): %s", attempts, e)
    except Exception:
        result = "unknown"
        log.exception("a notification email may or may not have been sent")
    with tenant_session(org_id) as s:
        s.execute(update(Notification).where(Notification.id.in_(ids)).values(
            email_status=result, email_after=datetime.now(UTC) + wait))
    return True


def _mail(org: Organization, rows: list[Notification]) -> tuple[str, str]:
    site = f"{get_settings().public_url.rstrip('/')}/w/{org.slug}"
    subject = rows[0].text if len(rows) == 1 else f"{len(rows)} things for you"
    parts = [f"{r.text}\n" + (f"“{r.excerpt}”\n" if r.excerpt else "") + f"{site}/{r.path}\n" for r in rows]
    return _line(f"{org.name}: {subject}", 150), "\n".join(
        [*parts, f"--\nChoose which emails you get: {site}/notifications\n"])


def forget_old() -> None:
    for org_id in workspaces_from("system_orgs_with_old_notices", KEEP_DAYS):
        with tenant_session(org_id) as s:
            s.execute(delete(Notification).where(Notification.created_at < func.now() - timedelta(days=KEEP_DAYS)))
