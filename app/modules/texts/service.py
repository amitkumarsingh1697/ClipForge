"""Texts made from clips. A worker writes them with the workspace's AI; people correct, approve and download them."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.core import storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.ai_gateway import service as ai
from app.modules.audit.service import record
from app.modules.brands.models import Brand
from app.modules.billing import service as billing
from app.modules.clients import service as clients
from app.modules.content.models import Clip, ContentProject
from app.modules.production import jobs
from app.modules.texts.models import WrittenText
from app.services import checks, writing

ENOUGH_WORDS = 8
NO_AI = "Choose an AI provider in the settings first. Without one you can still write it yourself."
FOR_THE_CLIP = "ideas"
LINKEDIN_LIMIT = 3000


def _load(s: TenantSession, ctx: Context, text_id: uuid.UUID) -> WrittenText:
    row = s.scalar(select(WrittenText).where(WrittenText.id == text_id, WrittenText.client_id.in_(clients.visible_ids(ctx)))
                   .with_for_update())
    if row is None:
        raise ApiError(404, "not_found", "This text was not found.")
    return row


def _clip(s: TenantSession, ctx: Context, clip_id: uuid.UUID) -> Clip:
    clip = s.scalar(select(Clip).where(Clip.id == clip_id, Clip.client_id.in_(clients.visible_ids(ctx))))
    if clip is None:
        raise ApiError(404, "not_found", "This clip was not found.")
    return clip


def listing(ctx: Context, clip_id: uuid.UUID) -> list[WrittenText]:
    with ctx.session() as s:
        _clip(s, ctx, clip_id)
        return list(s.scalars(select(WrittenText).where(WrittenText.clip_id == clip_id)
                              .order_by(WrittenText.created_at, WrittenText.id)))


def get(ctx: Context, text_id: uuid.UUID) -> WrittenText:
    with ctx.session() as s:
        return _load(s, ctx, text_id)


def avoided(ctx: Context, clip_id: uuid.UUID) -> list[str]:
    """Words that this clip's brand does not want."""
    with ctx.session() as s:
        voice = s.scalar(select(Brand.voice).join(ContentProject, ContentProject.brand_id == Brand.id)
                         .join(Clip, Clip.project_id == ContentProject.id).where(Clip.id == clip_id))
    return (voice or {}).get("avoid") or []


def notes(row: WrittenText, avoid: list[str]) -> list[str]:
    """What to look at before it is published."""
    if row.status != "ready" or row.kind == FOR_THE_CLIP:
        return []
    out = [c for _, c in checks.brand(f"{row.title}\n{row.body}", {"avoid": avoid})]
    if row.kind == "x":
        for n, post in enumerate(row.body.split(writing.BETWEEN), 1):
            if len(post.strip()) > writing.X_LIMIT:
                out.append(f"Post {n} has {len(post.strip())} characters. X takes {writing.X_LIMIT}.")
    if row.kind == "linkedin" and len(row.body) > LINKEDIN_LIMIT:
        out.append(f"It has {len(row.body)} characters. LinkedIn takes {LINKEDIN_LIMIT}.")
    return out


def _queue(s: TenantSession, row: WrittenText) -> None:
    billing.need_open(s)
    row.status, row.error = "writing", None
    s.flush()
    jobs.enqueue(s, "write", row.client_id, row.id, key=f"write:{row.id}:{uuid.uuid4()}")


def _needs_ai(ctx: Context) -> None:
    if not ai.choice(ctx).get("provider"):
        raise ApiError(409, "no_ai", NO_AI)


def _fits(kind: str, body: str) -> None:
    if kind == "quote_card" and len(body) > writing.CARD_LIMIT:
        raise ApiError(422, "invalid", f"A quote card has room for {writing.CARD_LIMIT} characters.", fields={"body": "too long"})


def create(ctx: Context, clip_id: uuid.UUID, kind: str, title: str, body: str) -> WrittenText:
    """With a body it is the person's own text. Without one, the AI writes."""
    with ctx.session() as s:
        _clip(s, ctx, clip_id)
    if not body:
        _needs_ai(ctx)
    _fits(kind, body)
    with ctx.session() as s:
        clip = _clip(s, ctx, clip_id)
        if kind == FOR_THE_CLIP:  # new ideas take the place of the old ones
            for old in s.scalars(select(WrittenText).where(WrittenText.clip_id == clip_id, WrittenText.kind == kind).with_for_update()):
                jobs.forget(s, [old.id])
                s.delete(old)
        row = WrittenText(client_id=clip.client_id, clip_id=clip.id, kind=kind, title=title, body=body, by_ai=not body,
                          status="ready", created_by=ctx.user_id)
        s.add(row)
        s.flush()
        if not body or kind == "quote_card":
            _queue(s, row)
        if kind != FOR_THE_CLIP:
            record(s, ctx, "text.created", "text", row.id, client_id=row.client_id, kind=kind)
        return row


def _to_change(s: TenantSession, ctx: Context, text_id: uuid.UUID, base_version: int) -> WrittenText:
    row = _load(s, ctx, text_id)
    if row.version != base_version:
        raise ApiError(409, "version_changed", "Someone changed this text in the meantime. Reload it first.")
    if jobs.unfinished(s, row.id):
        raise ApiError(409, "wrong_state", "This is still being made. Wait a moment.")
    return row


def _touch(row: WrittenText) -> None:
    row.version += 1
    row.approved_by = row.approved_at = None
    row.updated_at = datetime.now(UTC)


def change(ctx: Context, text_id: uuid.UUID, base_version: int, title: str, body: str) -> WrittenText:
    with ctx.session() as s:
        row = _to_change(s, ctx, text_id, base_version)
        if row.kind == FOR_THE_CLIP:
            raise ApiError(409, "wrong_state", "Ideas can't be changed. Use them in the clip.")
        _fits(row.kind, body)
        _touch(row)
        row.title, row.body, row.by_ai, row.status, row.error = title, body, False, "ready", None
        if row.kind == "quote_card":
            _queue(s, row)
        record(s, ctx, "text.changed", "text", row.id, client_id=row.client_id, kind=row.kind)
        return row


def rewrite(ctx: Context, text_id: uuid.UUID, base_version: int) -> WrittenText:
    """The AI writes another one in its place."""
    get(ctx, text_id)
    _needs_ai(ctx)
    with ctx.session() as s:
        row = _to_change(s, ctx, text_id, base_version)
        _touch(row)
        row.by_ai = True
        _queue(s, row)
        record(s, ctx, "text.changed", "text", row.id, client_id=row.client_id, kind=row.kind, rewritten=True)
        return row


def approve(ctx: Context, text_id: uuid.UUID, base_version: int, approved: bool) -> WrittenText:
    with ctx.session() as s:
        row = _to_change(s, ctx, text_id, base_version)
        if row.status != "ready" or row.kind == FOR_THE_CLIP:
            raise ApiError(409, "wrong_state", "Only a finished text can be approved.")
        row.approved_by, row.approved_at = (ctx.user_label, datetime.now(UTC)) if approved else (None, None)
        record(s, ctx, "text.approved" if approved else "text.approval_removed", "text", row.id, client_id=row.client_id,
               kind=row.kind)
        return row


def delete(ctx: Context, text_id: uuid.UUID) -> None:
    with ctx.session() as s:
        row = _load(s, ctx, text_id)
        jobs.forget(s, [row.id])
        record(s, ctx, "text.deleted", "text", row.id, client_id=row.client_id, kind=row.kind)
        s.delete(row)


def picture(row: WrittenText, download: bool = False) -> str | None:
    return row.picture_key and storage.link(row.picture_key, "image/jpeg", "quote.jpg" if download else None)
