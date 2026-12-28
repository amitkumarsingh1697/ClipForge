"""What people of the client see and do: through a link in an email, or signed in as a client approver.

They only ever get what was sent to them, and comments that were written for them. A link shows the clips to whoever
has it. Deciding and commenting also needs a code from the mailbox that the link was made for.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.core import rate_limit
from app.core.context import Context
from app.core.errors import ApiError
from app.core.mail import require_mail
from app.core.tenancy import TenantSession, tenant_session
from app.modules.audit.service import record
from app.modules.clients import service as clients
from app.modules.clients.models import Client
from app.modules.content.models import Clip, ClipVersion
from app.modules.identity import service as identity
from app.modules.identity.service import Mail
from app.modules.review import service, state
from app.modules.review.models import ApprovalDecision, ApprovalLink, ApprovalRequest, Comment
from app.modules.workspaces.models import Organization

CODE_FOR = timedelta(minutes=15)
MINUTE, HOUR, DAY = 60, 3600, 86_400
BROWSERS = 5  # in how many a link stays confirmed


@dataclass(frozen=True)
class Reader:
    """Someone of the client, and the requests they were sent."""
    org_id: uuid.UUID
    user_id: uuid.UUID | None
    user_label: str
    ip: str | None
    requests: Any  # a condition on ApprovalRequest
    link: ApprovalLink | None = None
    confirmed: bool = True

    def session(self) -> AbstractContextManager[TenantSession]:
        return tenant_session(self.org_id, self.user_id)

    @property
    def link_id(self) -> uuid.UUID | None:
        return self.link.id if self.link else None

    def mine(self, c: Comment) -> bool:
        return c.link_id == self.link.id if self.link else c.user_id == self.user_id


def _hash(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- the agency's side
def create_link(ctx: Context, client_id: uuid.UUID, clips: list[tuple[uuid.UUID, int]], name: str, email: str,
                note: str | None, days: int) -> tuple[ApprovalLink, str, Mail]:
    """Sends the newest versions of these clips to one person. Whoever was asked before keeps their own link."""
    require_mail()
    rate_limit.hit("approval-link", str(ctx.org_id), 300, DAY)
    rate_limit.hit("approval-link-to", f"{ctx.org_id} {email}", 30, DAY)
    # The workspace is part of the token, because the link can only be read from inside its workspace
    token = f"{ctx.org_id.hex}.{secrets.token_urlsafe(32)}"
    with ctx.session() as s:
        clients.load(s, ctx, client_id)
        wanted = dict(clips)
        rows = list(s.scalars(select(Clip).where(Clip.id.in_(wanted), Clip.client_id == client_id).order_by(Clip.id)
                              .with_for_update()))
        if len(rows) != len(wanted):
            raise ApiError(404, "not_found", "This clip was not found.")
        requests = [service.client_request(s, ctx, row, wanted[row.id]) for row in rows]
        s.flush()
        link = ApprovalLink(client_id=client_id, token_hash=_hash(token), reviewer_name=name, reviewer_email=email,
                            request_ids=[r.id for r in requests], note=note, expires_at=_now() + timedelta(days=days),
                            created_by=ctx.user_id, created_label=ctx.user_label)
        s.add(link)
        s.flush()
        same = identity.find_by_email(email)  # someone with an account who gets this link isn't told twice
        for row, request in zip(rows, requests):
            service.tell(s, ctx, state.asked(request.id), row, "{who} asks you to approve {clip}",
                         ("client_asked", "review.client"), excerpt=note, but=same.id if same else None)
            record(s, ctx, "clip.sent_to_client", "clip", row.id, client_id=client_id, title=row.title, to=email,
                   version=wanted[row.id])
        agency = s.scalars(select(Organization.name)).one()
    url = f"{get_settings().public_url.rstrip('/')}/portal#token={token}"
    what = "1 video" if len(rows) == 1 else f"{len(rows)} videos"
    return link, url, Mail(
        email, f"{agency}: {what} for your approval",
        f"{agency} asks you to look at {what} and to approve or request changes:\n\n{url}\n\n"
        f"The link works for {days} {'day' if days == 1 else 'days'}. You don't need an account. "
        "Before your first decision we send you a code, to be sure that it is you.\n")


def links(ctx: Context, client_id: uuid.UUID | None, clip_id: uuid.UUID | None) -> list[tuple[ApprovalLink, int]]:
    """The newest hundred, with the number of clips that wait for an answer."""
    q = select(ApprovalLink).where(ApprovalLink.client_id.in_(clients.visible_ids(ctx)))
    if client_id:
        q = q.where(ApprovalLink.client_id == client_id)
    with ctx.session() as s:
        if clip_id:
            about = list(s.scalars(select(ApprovalRequest.id).where(ApprovalRequest.clip_id == clip_id)))
            q = q.where(ApprovalLink.request_ids.overlap(about))
        found = list(s.scalars(q.order_by(ApprovalLink.created_at.desc()).limit(100)))
        pending = set(s.scalars(select(ApprovalRequest.id).where(
            ApprovalRequest.id.in_({r for x in found for r in x.request_ids}), ApprovalRequest.status == "pending")))
        return [(x, len(pending.intersection(x.request_ids))) for x in found]


def revoke(ctx: Context, link_id: uuid.UUID) -> None:
    with ctx.session() as s:
        link = s.scalar(select(ApprovalLink).where(ApprovalLink.id == link_id,
                                                   ApprovalLink.client_id.in_(clients.visible_ids(ctx))).with_for_update())
        if link is None:
            raise ApiError(404, "not_found", "This link was not found.")
        if link.revoked_at is None:
            link.revoked_at = _now()
            record(s, ctx, "approval_link.revoked", "approval_link", link.id, client_id=link.client_id,
                   email=link.reviewer_email)


# ---------------------------------------------------------------- coming in
def with_link(token: str, proof: str | None, ip: str | None) -> Reader:
    """The same answer for a link that is unknown, revoked or expired, or whose workspace is gone."""
    try:
        org_id = uuid.UUID(hex=token.partition(".")[0])
    except ValueError:
        org_id = None
    link = None
    if org_id:
        with tenant_session(org_id) as s:
            link = s.scalar(select(ApprovalLink).join(Organization, Organization.id == ApprovalLink.org_id).where(
                ApprovalLink.token_hash == _hash(token), ApprovalLink.revoked_at.is_(None),
                ApprovalLink.expires_at > _now(), Organization.deleted_at.is_(None)))
            if link and link.opened_at is None:
                link.opened_at = _now()
    if link is None:
        rate_limit.hit("portal-ip", rate_limit.network(ip), 20, MINUTE)
        raise ApiError(404, "link_closed", "This link doesn't work any more. Please ask for a new one.")
    confirmed = bool(proof) and any(hmac.compare_digest(_hash(proof), p) for p in link.proof_hashes)
    return Reader(org_id, None, f"{link.reviewer_name} <{link.reviewer_email}>", ip,
                  ApprovalRequest.id.in_(link.request_ids), link, confirmed)


def signed_in(ctx: Context) -> Reader:
    return Reader(ctx.org_id, ctx.user_id, ctx.user_label, ctx.ip,
                  ApprovalRequest.client_id.in_(clients.visible_ids(ctx)) & (ApprovalRequest.stage == "client"))


def send_code(who: Reader) -> Mail:
    require_mail()
    rate_limit.hit("portal-mail", str(who.link.id), 5, HOUR)
    code = f"{secrets.randbelow(1_000_000):06}"
    with who.session() as s:
        link = s.get(ApprovalLink, who.link.id)
        link.code_hash, link.code_until = _hash(f"{link.id} {code}"), _now() + CODE_FOR
        agency = s.scalars(select(Organization.name)).one()
    return Mail(link.reviewer_email, f"Your code for {agency}",
                f"{code}\n\nEnter this code on the page with your videos. It works for 15 minutes.\n"
                "If you did not ask for it, ignore this email.\n")


def confirm(who: Reader, code: str) -> str:
    """A secret for this browser, which shows from now on that the mailbox belongs to the person using it."""
    rate_limit.hit("portal-code", str(who.link.id), 10, 15 * MINUTE)  # a new code doesn't give new tries
    with who.session() as s:
        link = s.scalars(select(ApprovalLink).where(ApprovalLink.id == who.link.id).with_for_update()).one()
        if (link.code_hash is None or link.code_until < _now()
                or not hmac.compare_digest(link.code_hash, _hash(f"{link.id} {code}"))):
            raise ApiError(400, "wrong_code", "This code is not right, or it is too old. You can ask for a new one.")
        proof = secrets.token_urlsafe(32)
        link.code_hash = link.code_until = None
        link.proof_hashes = [*link.proof_hashes, _hash(proof)][-BROWSERS:]
    return proof


# ---------------------------------------------------------------- looking and deciding
def agency_name(who: Reader) -> str:
    with who.session() as s:
        return s.scalars(select(Organization.name)).one()


def items(who: Reader) -> list[tuple[ApprovalRequest, Clip, ClipVersion, ApprovalDecision | None, str, list[tuple[Comment, int]]]]:
    """What was sent to this person, what waits first, with the client's name and the comments written for them."""
    with who.session() as s:
        rows = [tuple(r) for r in s.execute(
            select(ApprovalRequest, Clip, ClipVersion, ApprovalDecision, Client.name)
            .join(Clip, Clip.id == ApprovalRequest.clip_id).join(ClipVersion, ClipVersion.id == ApprovalRequest.version_id)
            .join(Client, Client.id == ApprovalRequest.client_id)
            .outerjoin(ApprovalDecision, ApprovalDecision.request_id == ApprovalRequest.id)
            .where(who.requests, ApprovalRequest.status != "cancelled")
            .order_by((ApprovalRequest.status == "pending").desc(), ApprovalRequest.created_at.desc(), ApprovalRequest.id)
            .limit(100))]
        said: dict[uuid.UUID, list] = {}
        for c, version in s.execute(
                select(Comment, ClipVersion.version).join(ClipVersion, ClipVersion.id == Comment.version_id)
                .where(Comment.clip_id.in_({r[0].clip_id for r in rows}), Comment.visibility == "client")
                .order_by(Comment.created_at, Comment.id)):
            said.setdefault(c.clip_id, []).append((c, version))
        return [(*r, said.get(r[0].clip_id, [])) for r in rows]


def _check(who: Reader) -> None:
    if not who.confirmed:
        raise ApiError(403, "code_needed", "Please confirm your email first.")


def decide(who: Reader, request_id: uuid.UUID, decision: str, reason: str | None, content_hash: str) -> None:
    _check(who)
    with who.session() as s:
        found, row = service.open_request(s, who.requests, request_id)
        service.settle(s, who, found, row, decision, reason, content_hash, link_id=who.link_id)


def comment(who: Reader, request_id: uuid.UUID, body: str, at_s: float | None, parent_id: uuid.UUID | None) -> None:
    _check(who)
    with who.session() as s:
        found, row = service.open_request(s, who.requests, request_id)
        if found.status in ("superseded", "cancelled"):
            raise ApiError(409, "version_changed", "This clip was changed in the meantime.")
        version = s.get(ClipVersion, found.version_id).version
        service.add_comment(s, who, row, version, body, at_s, parent_id, "client", from_client=True,
                            asked_by=[found.requested_by], link_id=who.link_id)
