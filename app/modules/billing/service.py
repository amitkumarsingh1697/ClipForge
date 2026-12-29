"""What a workspace's plan allows, and what it has used. Buying a plan is in subscriptions.py.

Every check first locks the workspace's row. A second request waits there until the first has committed, and then sees
what the first one added, so two requests at the same moment can't both take the last place.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.billing.models import Plan, Usage
from app.modules.clients.models import Client
from app.modules.content.models import ClipVersion, SourceVideo
from app.modules.production.models import Job
from app.modules.uploads.models import Upload
from app.modules.workspaces.models import Invitation, Membership, Organization, Role

GB = 1024 ** 3
LIMITS = {"clients": "{} active clients", "seats": "{} team members, open invitations included",
          "processing_minutes": "{} minutes of video a month", "storage_gb": "{} GB of storage"}


@dataclass(frozen=True)
class Standing:
    plan: str
    name: str
    limits: dict
    used: dict[str, float]
    month_start: datetime


def month_start(s: TenantSession) -> datetime:
    """In the workspace's own time zone."""
    tz = Organization.timezone
    return s.scalar(select(func.timezone(tz, func.date_trunc("month", func.timezone(tz, func.now())))))


# ---------------------------------------------------------------- counting
def _clients(s: TenantSession) -> int:
    return s.scalar(select(func.count(Client.id)).where(Client.status != "archived"))


def _seats(s: TenantSession) -> int:
    """People of the agency. Client-side people are free."""
    team = Role.is_external.is_(False)
    members = select(func.count(Membership.id)).join(Role, Role.id == Membership.role_id)
    invited = select(func.count(Invitation.id)).join(Role, Role.id == Invitation.role_id)
    return (s.scalar(members.where(team, Membership.status == "active"))
            + s.scalar(invited.where(team, Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None),
                                     Invitation.expires_at > func.now())))


def _processing_minutes(s: TenantSession) -> float:
    """Counted when a video is done, plus the videos a worker has opened and not finished."""
    done = s.scalar(select(func.coalesce(func.sum(Usage.quantity), 0)).where(
        Usage.metric == "processing_seconds", Usage.occurred_at >= month_start(s)))
    now = s.scalar(select(func.coalesce(func.sum(SourceVideo.duration_s), 0)).where(SourceVideo.id.in_(
        select(Job.subject_id).where(Job.kind == "ingest", Job.status.in_(("queued", "running"))))))
    return (float(done) + float(now)) / 60


def _storage_gb(s: TenantSession) -> float:
    uploads = s.scalar(select(func.coalesce(func.sum(Upload.bytes), 0)).where(Upload.status != "used"))
    sources = s.scalar(select(func.coalesce(func.sum(SourceVideo.bytes), 0)).where(SourceVideo.object_key.is_not(None)))
    files = select(ClipVersion.video_key, func.max(ClipVersion.bytes).label("bytes")).group_by(ClipVersion.video_key)
    clips = s.scalar(select(func.coalesce(func.sum(files.subquery().c.bytes), 0)))
    return float(uploads + sources + clips) / GB


COUNT = {"clients": _clients, "seats": _seats, "processing_minutes": _processing_minutes, "storage_gb": _storage_gb}


# ---------------------------------------------------------------- limits
def _limits(s: TenantSession) -> dict:
    return s.scalar(select(Plan.limits).join(Organization, Organization.plan_id == Plan.id))


def need_open(s: TenantSession) -> dict:
    """402 when the workspace is paused, for work that no limit counts. Reading, downloading and deleting always work."""
    limits = _limits(s)
    if limits.get("closed"):
        raise ApiError(402, "plan_paused", "This workspace is paused, because it has no plan. An owner can choose one in Settings, Billing.")
    return limits


def need(s: TenantSession, what: str, more: float = 1) -> None:
    """402 when `more` does not fit. Call it in the transaction that adds: before adding, or after it with 0."""
    s.execute(select(Organization.id).with_for_update(key_share=True))
    limit = need_open(s).get(what)
    if limit is not None and COUNT[what](s) + more > limit:
        raise ApiError(402, "plan_limit", f"Your plan includes {LIMITS[what].format(limit)}.")


def count(s: TenantSession, metric: str, quantity: float, key: str, client_id: uuid.UUID | None = None) -> None:
    s.execute(insert(Usage).values(org_id=s.org_id, client_id=client_id, metric=metric, quantity=quantity,
                                   idempotency_key=key)
              .on_conflict_do_nothing(index_elements=[Usage.org_id, Usage.idempotency_key]))


def standing(ctx: Context) -> Standing:
    with ctx.session() as s:
        plan = s.scalar(select(Plan).join(Organization, Organization.plan_id == Plan.id))
        used = {k: math.ceil(f(s) * 100) / 100 for k, f in COUNT.items()}
        return Standing(plan.id, plan.name, plan.limits, used, month_start(s))
