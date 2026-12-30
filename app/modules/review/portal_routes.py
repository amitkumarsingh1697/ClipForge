from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request, Response
from pydantic import BaseModel, EmailStr, Field, StringConstraints

from app.core import storage
from app.core.context import Context
from app.core.mail import send_later
from app.core.web_app import https
from app.modules.content.schemas import Format
from app.modules.identity.deps import From
from app.modules.notifications.service import person
from app.modules.review import portal
from app.modules.review.models import ApprovalLink
from app.modules.review.routes import Body, Decision, NewDecision, RequestStatus
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input, Name

router = APIRouter(tags=["client portal"])
ORG = "/orgs/{org_id}"
See = Annotated[Context, Depends(require("sources.create", "review.internal"))]
Send = Annotated[Context, Depends(require("clients.manage", "posts.schedule"))]
Theirs = Annotated[Context, Depends(require("review.client"))]
POST_TEXTS = "instagram", "tiktok", "facebook", "youtube_description"


# ---------------------------------------------------------------- the agency's side
class ClipVersionId(Input):
    clip_id: uuid.UUID
    version: Annotated[int, Field(ge=1)]


class NewLink(Input):
    clips: Annotated[list[ClipVersionId], Field(min_length=1, max_length=50)]
    reviewer_name: Name
    reviewer_email: EmailStr
    note: Body | None = None
    days: Annotated[int, Field(ge=1, le=30)] = 7


class LinkOut(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    reviewer_name: str
    reviewer_email: str
    status: Literal["open", "done", "expired", "revoked"]
    clips: int
    waiting: int
    opened_at: datetime | None
    expires_at: datetime
    created_by: str
    created_at: datetime


class LinkList(BaseModel):
    items: list[LinkOut]


class LinkMade(BaseModel):
    link: LinkOut
    url: str  # shown once: only its hash is stored


def _link(x: ApprovalLink, waiting: int) -> LinkOut:
    status = ("revoked" if x.revoked_at else "done" if not waiting else
              "expired" if x.expires_at < datetime.now(UTC) else "open")
    return LinkOut(id=x.id, client_id=x.client_id, reviewer_name=x.reviewer_name, reviewer_email=x.reviewer_email,
                   status=status, clips=len(x.request_ids), waiting=waiting, opened_at=x.opened_at, expires_at=x.expires_at,
                   created_by=person(x.created_label), created_at=x.created_at)


@router.get(ORG + "/approval-links")
def list_links(ctx: See, client_id: uuid.UUID | None = None, clip_id: uuid.UUID | None = None) -> LinkList:
    return LinkList(items=[_link(*x) for x in portal.links(ctx, client_id, clip_id)])


@router.post(ORG + "/clients/{client_id}/approval-links", status_code=201)
def send_to_client(client_id: uuid.UUID, body: NewLink, ctx: Send, tasks: BackgroundTasks) -> LinkMade:
    """Emails the link, and returns it once so that it can also be sent another way."""
    link, url, mail = portal.create_link(ctx, client_id, [(c.clip_id, c.version) for c in body.clips], body.reviewer_name,
                                         body.reviewer_email, body.note, body.days)
    tasks.add_task(send_later, mail.to, mail.subject, mail.body)
    return LinkMade(link=_link(link, len(link.request_ids)), url=url)


@router.delete(ORG + "/approval-links/{link_id}", status_code=204)
def revoke_link(link_id: uuid.UUID, ctx: Send) -> None:
    portal.revoke(ctx, link_id)


# ---------------------------------------------------------------- the client's side
class PortalComment(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    version: int
    at_s: float | None
    body: str
    author: str
    mine: bool
    created_at: datetime


class PortalDecision(BaseModel):
    decision: Decision
    reason: str | None
    by: str
    at: datetime


class PortalItem(BaseModel):
    request_id: uuid.UUID
    clip_id: uuid.UUID
    client: str
    title: str | None
    format: Format
    status: RequestStatus  # superseded: the agency has changed the clip since
    version: int
    content_hash: str
    duration_s: float
    texts: dict[str, str]  # what will be posted with it, by platform
    video_url: str | None  # works for ten minutes; none when there is a newer version
    cover_url: str | None
    decision: PortalDecision | None
    comments: list[PortalComment]


class PortalPage(BaseModel):
    agency: str
    agency_logo_url: str | None
    items: list[PortalItem]


class LinkPage(PortalPage):
    reviewer: str
    email: str  # only a part of it
    confirmed: bool  # whether this browser may decide
    note: str | None
    asked_by: str
    expires_at: datetime


class Code(Input):
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")]


class NewPortalComment(Input):
    body: Body
    at_s: Annotated[float, Field(ge=0)] | None = None
    parent_id: uuid.UUID | None = None


def _page(who: portal.Reader) -> dict:
    out = []
    for r, clip, v, d, client, said in portal.items(who):
        gone = r.status == "superseded"
        out.append(PortalItem(
            request_id=r.id, clip_id=clip.id, client=client, title=v.edit_spec.get("title") or clip.title, format=clip.format,
            status=r.status, version=v.version, content_hash=v.content_hash.hex(), duration_s=v.duration_s,
            texts={k: v.copy[k] for k in POST_TEXTS if isinstance(v.copy.get(k), str) and v.copy[k]},
            video_url=None if gone else storage.link(v.video_key, "video/mp4"),
            cover_url=storage.cover_link(v.cover_key) if v.cover_key and not gone else None,
            decision=d and PortalDecision(decision=d.decision, reason=d.reason, by=d.on_behalf_of or person(d.actor_label), at=d.decided_at),
            comments=[PortalComment(id=c.id, parent_id=c.parent_id, version=n, at_s=c.at_s, body=c.body,
                                    author=person(c.actor_label), mine=who.mine(c), created_at=c.created_at) for c, n in said]))
    org = portal.agency(who)
    return {"agency": org.name, "agency_logo_url": org.logo_key and storage.link(org.logo_key, "image/png"), "items": out}


def _cookie(link: ApprovalLink) -> str:
    return f"clipforge_link_{link.id.hex[:12]}"


def _with_link(request: Request, visitor: From, x_approval_link: Annotated[str, Header(max_length=200)]) -> portal.Reader:
    # The secret comes in a header, so that it is in no address and no log. A header of its own also means that no other
    # site can make a browser send it
    who = portal.with_link(x_approval_link, None, visitor.ip)
    proof = request.cookies.get(_cookie(who.link))
    return portal.with_link(x_approval_link, proof, visitor.ip) if proof else who


Guest = Annotated[portal.Reader, Depends(_with_link)]


@router.get("/portal")
def open_link(who: Guest) -> LinkPage:
    name, _, domain = who.link.reviewer_email.partition("@")
    return LinkPage(**_page(who), reviewer=who.link.reviewer_name, email=f"{name[0]}…@{domain}", confirmed=who.confirmed,
                    note=who.link.note, asked_by=person(who.link.created_label), expires_at=who.link.expires_at)


@router.post("/portal/code", status_code=202)
def send_code(who: Guest, tasks: BackgroundTasks) -> None:
    mail = portal.send_code(who)
    tasks.add_task(send_later, mail.to, mail.subject, mail.body)


@router.post("/portal/confirm", status_code=204)
def confirm(body: Code, who: Guest, response: Response) -> None:
    response.set_cookie(_cookie(who.link), portal.confirm(who, body.code), path="/api/v1/portal", secure=https(), httponly=True,
                        samesite="strict", max_age=max(1, int((who.link.expires_at - datetime.now(UTC)).total_seconds())))


@router.post("/portal/requests/{request_id}/decisions")
def decide(request_id: uuid.UUID, body: NewDecision, who: Guest) -> LinkPage:
    portal.decide(who, request_id, body.decision, body.reason, body.content_hash)
    return open_link(who)


@router.post("/portal/requests/{request_id}/comments")
def comment(request_id: uuid.UUID, body: NewPortalComment, who: Guest) -> LinkPage:
    portal.comment(who, request_id, body.body, body.at_s, body.parent_id)
    return open_link(who)


# The same for client approvers, who have an account
@router.get(ORG + "/client-review")
def open_signed_in(ctx: Theirs) -> PortalPage:
    return PortalPage(**_page(portal.signed_in(ctx)))


@router.post(ORG + "/client-review/{request_id}/decisions")
def decide_signed_in(request_id: uuid.UUID, body: NewDecision, ctx: Theirs) -> PortalPage:
    portal.decide(portal.signed_in(ctx), request_id, body.decision, body.reason, body.content_hash)
    return open_signed_in(ctx)


@router.post(ORG + "/client-review/{request_id}/comments")
def comment_signed_in(request_id: uuid.UUID, body: NewPortalComment, ctx: Theirs) -> PortalPage:
    portal.comment(portal.signed_in(ctx), request_id, body.body, body.at_s, body.parent_id)
    return open_signed_in(ctx)
