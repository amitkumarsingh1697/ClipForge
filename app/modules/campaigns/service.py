"""Campaigns of a client. Their projects point to them (content_projects.campaign_id)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select

from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.audit.service import record
from app.modules.brands import service as brands
from app.modules.campaigns.models import Campaign
from app.modules.clients import service as clients
from app.modules.notifications import service as notifications
from app.modules.content.models import Clip, ContentProject


def load(s: TenantSession, ctx: Context, campaign_id: uuid.UUID, lock: bool = False) -> Campaign:
    q = select(Campaign).where(Campaign.id == campaign_id, Campaign.client_id.in_(clients.visible_ids(ctx)))
    row = s.scalar(q.with_for_update() if lock else q)
    if row is None:
        raise ApiError(404, "not_found", "This campaign was not found.")
    return row


def listing(ctx: Context, limit: int, after: tuple[datetime, uuid.UUID] | None, client_id: uuid.UUID | None,
            status: str | None, find: str | None) -> list[Campaign]:
    """The newest first. Archived campaigns appear only when asked for."""
    q = select(Campaign).where(Campaign.client_id.in_(clients.visible_ids(ctx)))
    q = q.where(Campaign.status == status) if status else q.where(Campaign.status != "archived")
    if client_id:
        q = q.where(Campaign.client_id == client_id)
    if find:
        q = q.where(Campaign.name.icontains(find, autoescape=True))
    if after:
        made, last = after
        q = q.where((Campaign.created_at < made) | (Campaign.created_at == made) & (Campaign.id < last))
    with ctx.session() as s:
        return list(s.scalars(q.order_by(Campaign.created_at.desc(), Campaign.id.desc()).limit(limit)))


def get(ctx: Context, campaign_id: uuid.UUID) -> Campaign:
    with ctx.session() as s:
        return load(s, ctx, campaign_id)


def counts(ctx: Context, campaign_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int, int]]:
    """(projects, finished projects, finished clips) of each campaign."""
    mine = ContentProject.campaign_id.in_(campaign_ids)
    with ctx.session() as s:
        projects = {c: (n, done) for c, n, done in s.execute(
            select(ContentProject.campaign_id, func.count(),
                   func.count().filter(ContentProject.stage.in_(("published", "archived"))))
            .where(mine).group_by(ContentProject.campaign_id))}
        ready = dict(s.execute(
            select(ContentProject.campaign_id, func.count()).join(Clip, Clip.project_id == ContentProject.id)
            .where(mine, Clip.render_status == "ready").group_by(ContentProject.campaign_id)).all())
    return {c: (*projects.get(c, (0, 0)), ready.get(c, 0)) for c in campaign_ids}


def _check(row: Campaign) -> None:
    if row.starts_on and row.ends_on and row.ends_on < row.starts_on:
        raise ApiError(422, "invalid", "The campaign ends before it starts.", fields={"ends_on": "The end is before the start."})
    if (row.budget_minor is None) != (row.currency is None):
        raise ApiError(422, "invalid", "A budget needs an amount and a currency.", fields={"budget_minor": "incomplete"})


def _tell_owner(s: TenantSession, ctx: Context, row: Campaign, before: uuid.UUID | None) -> None:
    if row.owner_membership_id != before:
        notifications.given(s, ctx, row.owner_membership_id, row.client_id, f"the campaign “{row.name}”", f"campaigns/{row.id}")


def create(ctx: Context, brand_id: uuid.UUID, values: dict) -> Campaign:
    with ctx.session() as s:
        brand = brands.load(s, ctx, brand_id)
        clients.check_staff(s, brand.client_id, values.get("owner_membership_id"))
        row = Campaign(client_id=brand.client_id, brand_id=brand.id, **values)
        _check(row)
        s.add(row)
        s.flush()
        record(s, ctx, "campaign.created", "campaign", row.id, client_id=row.client_id, name=row.name)
        _tell_owner(s, ctx, row, None)
        return row


def change(ctx: Context, campaign_id: uuid.UUID, base_version: int, values: dict) -> Campaign:
    with ctx.session() as s:
        row = load(s, ctx, campaign_id, lock=True)
        if row.version != base_version:
            raise ApiError(409, "version_changed", "Someone else changed this campaign. Reload it first.")
        if values.get("owner_membership_id") != row.owner_membership_id:
            clients.check_staff(s, row.client_id, values.get("owner_membership_id"))
        before = row.owner_membership_id
        for k, v in values.items():
            setattr(row, k, v)
        _check(row)
        _tell_owner(s, ctx, row, before)
        row.version += 1
        record(s, ctx, "campaign.changed", "campaign", row.id, client_id=row.client_id, name=row.name,
               fields=sorted(values))
        return row


def required_words(s: TenantSession, project_id: uuid.UUID) -> str:
    """The hashtags and mentions without which nobody pays for a clip of this project."""
    pay = s.scalar(select(Campaign.pay).join(ContentProject, ContentProject.campaign_id == Campaign.id)
                   .where(ContentProject.id == project_id)) or {}
    return " ".join([*(f"#{t}" for t in pay.get("hashtags", [])), *(f"@{m}" for m in pay.get("mentions", []))])
