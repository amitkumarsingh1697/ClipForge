from __future__ import annotations

import ipaddress
import uuid
from typing import Protocol

from sqlalchemy import or_, select

from app.core.context import Context
from app.core.tenancy import TenantSession
from app.modules.audit.models import AuditEvent
from app.modules.clients.models import ClientAssignment
from app.utils.logs import request_id


class Actor(Protocol):
    """A signed-in member, or someone of a client who came through a link."""
    user_id: uuid.UUID | None
    user_label: str
    ip: str | None


def address(ip: str | None) -> str | None:
    try:
        return str(ipaddress.ip_address(ip or ""))
    except ValueError:
        return None


def record(s: TenantSession, ctx: Context | Actor, action: str, subject_type: str, subject_id: uuid.UUID | str, *,
           client_id: uuid.UUID | None = None, **detail) -> None:
    """In the same transaction as the change, so neither exists without the other. Never put secrets in `detail`."""
    s.add(AuditEvent(actor_user=ctx.user_id, actor_label=ctx.user_label, action=action, subject_type=subject_type,
                     subject_id=str(subject_id), client_id=client_id, detail=detail, ip=address(ctx.ip),
                     request_id=request_id.get()))


def events(ctx: Context, limit: int, before: int | None, client_id: uuid.UUID | None) -> list[AuditEvent]:
    q = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if before is not None:
        q = q.where(AuditEvent.id < before)
    if client_id:
        q = q.where(AuditEvent.client_id == client_id)
    if not ctx.all_clients:
        q = q.where(or_(AuditEvent.actor_user == ctx.user_id, AuditEvent.client_id.in_(
            select(ClientAssignment.client_id).where(ClientAssignment.membership_id == ctx.membership_id))))
    with ctx.session() as s:
        return list(s.scalars(q))
