"""Templates for projects: some that come with ClipForge, and the workspace's own, for one client or for all."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.audit.service import record
from app.modules.clients import service as clients
from app.modules.templates.models import Template

CALM = {"jump_cuts": True, "zoom": False, "tease": False, "replay": False, "beat": False}
LIVELY = {"jump_cuts": True, "zoom": True, "tease": True, "replay": True, "beat": True}
# key: (name, what it is for, options). The look is left out: it stays the brand's
BUILT_IN: dict[str, tuple[str, str, dict[str, Any]]] = {
    "podcast": ("Podcast highlights", "Quotable exchanges from a long conversation.", CALM | {
        "ranking": "podcast", "clip_seconds": 45, "clips": 5, "tease": True,
        "brief": "Make people want to hear the whole conversation."}),
    "educational": ("Educational tips", "One useful idea per clip, explained completely.", CALM | {
        "ranking": "educational", "clip_seconds": 45, "clips": 5,
        "brief": "Say what the viewer will be able to do after this clip."}),
    "interview": ("Interview answers", "A short question with its whole answer.", CALM | {
        "ranking": "interview", "clip_seconds": 60, "clips": 4, "jump_cuts": False,
        "brief": "Ask the question in the hook and let the clip answer it."}),
    "gaming": ("Gaming moments", "Great plays and fails, fast and loud.", LIVELY | {
        "ranking": "gaming", "clip_seconds": 25, "clips": 5,
        "brief": "Make people wait for the play without giving it away."}),
    "promo": ("Product promo", "What a product does for its customers.", CALM | {
        "ranking": "promotional", "clip_seconds": 30, "clips": 3, "zoom": True, "beat": True,
        "brief": "Name one concrete benefit and say where to learn more. Promise nothing that is not said in the clip."}),
    "testimonial": ("Customer testimonial", "A customer tells what changed for them.", CALM | {
        "ranking": "promotional", "clip_seconds": 40, "clips": 3, "jump_cuts": False,
        "brief": "Use the customer's own words. Do not make their result sound larger than they say."}),
    "thought_leadership": ("Thought leadership", "An expert's opinion with the reason behind it.", CALM | {
        "ranking": "thought_leadership", "clip_seconds": 50, "clips": 4,
        "brief": "State the opinion clearly and invite people from the same field to answer."}),
    "ad": ("Short ad", "Fifteen to twenty seconds with one message.", CALM | {
        "ranking": "promotional", "clip_seconds": 18, "clips": 3, "zoom": True, "beat": True, "cover_intro": False,
        "brief": "Open with the problem, name the solution and end with the call to action."})}

NAME_TAKEN = ApiError(409, "name_taken", "There is already a template with this name.", fields={"name": "taken"})


def _visible(ctx: Context):
    return select(Template).where(or_(Template.client_id.is_(None), Template.client_id.in_(clients.visible_ids(ctx))))


def _load(s: TenantSession, ctx: Context, template_id: uuid.UUID) -> Template:
    row = s.scalar(_visible(ctx).where(Template.id == template_id).with_for_update())
    if row is None:
        raise ApiError(404, "not_found", "This template was not found.")
    return row


def listing(ctx: Context, client_id: uuid.UUID | None) -> list[Template]:
    """With `client_id`: what a project of this client can start with."""
    q = _visible(ctx).order_by(Template.name)
    if client_id:
        q = q.where(or_(Template.client_id.is_(None), Template.client_id == client_id))
    with ctx.session() as s:
        return list(s.scalars(q))


def save(ctx: Context, template_id: uuid.UUID | None, values: dict) -> Template:
    try:
        with ctx.session() as s:
            row = _load(s, ctx, template_id) if template_id else Template()
            if values.get("client_id"):
                clients.load(s, ctx, values["client_id"])
            for k, v in values.items():
                setattr(row, k, v)
            s.add(row)
            s.flush()
            record(s, ctx, "template.changed" if template_id else "template.created", "template", row.id,
                   client_id=row.client_id, name=row.name)
            return row
    except IntegrityError:
        raise NAME_TAKEN from None


def delete(ctx: Context, template_id: uuid.UUID) -> None:
    with ctx.session() as s:
        row = _load(s, ctx, template_id)
        record(s, ctx, "template.deleted", "template", row.id, client_id=row.client_id, name=row.name)
        s.delete(row)
