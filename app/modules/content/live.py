"""Live streams of a project: start watching one, see how it goes, and choose from its moments."""
from __future__ import annotations

import time
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import JSONB

from app import live as studio
from app.config import get_settings
from app.core import storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.engine.context import EngineContext, use
from app.modules.audit.service import record
from app.modules.billing import service as billing
from app.modules.content import service
from app.modules.content.models import Clip, ContentProject, SourceVideo
from app.modules.production import jobs
from app.modules.production.live_store import store_for


def add(ctx: Context, project_id: uuid.UUID, url: str, title: str | None, options: dict) -> SourceVideo:
    if not get_settings().video_links:
        raise ApiError(503, "not_configured", "Live streams are not switched on for this server.")
    with ctx.session() as s:
        project = service.takes_videos(s, ctx, project_id)
        # Locked, so that the same stream can't be started twice at once
        s.scalar(select(ContentProject.id).where(ContentProject.id == project_id).with_for_update())
        same = select(SourceVideo.id).where(SourceVideo.project_id == project_id, SourceVideo.origin == "live",
                                            SourceVideo.live_id.is_(None), SourceVideo.origin_name == url)
        if jobs.unfinished(s, same):
            raise ApiError(409, "wrong_state", "This stream is being watched already.")
        return service.add_row(s, ctx, project, url, title or "Live stream", options, job="live", origin="live",
                               notes={"named": title is not None})


def _stream(s: TenantSession, ctx: Context, stream_id: uuid.UUID) -> SourceVideo:
    row = service.load(s, ctx, SourceVideo, stream_id, "stream")
    if row.live_id or row.origin != "live":
        raise ApiError(404, "not_found", "This stream was not found.")
    return row


def _moment(s: TenantSession, ctx: Context, moment_id: uuid.UUID) -> SourceVideo:
    row = service.load(s, ctx, SourceVideo, moment_id, "moment")
    if row.live_id is None:
        raise ApiError(404, "not_found", "This moment was not found.")
    return row


def state(ctx: Context, stream_id: uuid.UUID) -> tuple[SourceVideo, list[tuple[SourceVideo, list[Clip], str | None]]]:
    """The stream, and its moments with their clips and a link to the video, the newest first."""
    with ctx.session() as s:
        stream = _stream(s, ctx, stream_id)
        moments = list(s.scalars(select(SourceVideo).where(SourceVideo.live_id == stream.id)
                                 .order_by(SourceVideo.created_at.desc()).limit(200)))
        clips: dict[uuid.UUID, list[Clip]] = {}
        for c in s.scalars(select(Clip).where(Clip.source_id.in_([m.id for m in moments])).order_by(Clip.created_at)):
            clips.setdefault(c.source_id, []).append(c)
    return stream, [(m, clips.get(m.id, []), m.object_key and storage.cover_link(m.object_key, "video/mp4")) for m in moments]


def mark(ctx: Context, stream_id: uuid.UUID) -> None:
    """What just happened becomes a moment."""
    with ctx.session() as s:
        row = _stream(s, ctx, stream_id)
        if row.engine_status != "recording":
            raise ApiError(409, "wrong_state", "This stream is not being watched now.")
        s.execute(update(SourceVideo).where(SourceVideo.id == row.id).values(engine_meta=SourceVideo.engine_meta.op("||")(
            func.jsonb_build_object("mark", func.jsonb_build_object("at", time.time()), type_=JSONB))))


def choose(ctx: Context, moment_id: uuid.UUID, start: float, end: float) -> None:
    """Clips of this part of the moment, one for each shape."""
    with ctx.session() as s:
        billing.need_open(s)
        row = _moment(s, ctx, moment_id)

    def dispatch(task: str, clip_id: str) -> None:
        with ctx.session() as s:
            jobs.enqueue(s, "render", row.client_id, uuid.UUID(clip_id))
    with use(EngineContext(get_settings(), store_for(row, ctx.org_id), {}, dispatch)):
        try:
            studio.choose(row.id.hex, start, end)
        except studio.NotPossible as e:
            raise ApiError(409, "wrong_state", str(e)) from None
    with ctx.session() as s:
        record(s, ctx, "moment.chosen", "source", row.id, client_id=row.client_id, title=row.title)


def drop(ctx: Context, moment_id: uuid.UUID) -> None:
    with ctx.session() as s:
        row = _moment(s, ctx, moment_id)
    with use(EngineContext(get_settings(), store_for(row, ctx.org_id), {}, None)):
        try:
            studio.drop(row.id.hex)
        except studio.NotPossible as e:
            raise ApiError(409, "wrong_state", str(e)) from None
