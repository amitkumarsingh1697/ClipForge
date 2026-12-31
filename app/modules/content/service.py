"""Projects, source videos and clips. A finished clip is a version that never changes; an edit makes the next one."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import PurePath
from typing import Any

from sqlalchemy import Date, Select, cast, func, select, update

from app import pipeline
from app.config import get_settings
from app.core import storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.pictures import check_cover
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.engine.context import EngineContext, use
from app.modules.audit.service import record
from app.modules.billing import service as billing
from app.modules.brands import service as brands
from app.modules.brands.models import Brand
from app.modules.campaigns import service as campaigns
from app.modules.campaigns.models import Campaign
from app.modules.clients import service as clients
from app.modules.content import captions
from app.modules.content.models import Clip, ClipPicture, ClipVersion, ContentProject, SourceVideo
from app.modules.notifications import service as notifications
from app.modules.posts.models import Post
from app.modules.production import jobs
from app.modules.review import state as review
from app.modules.uploads import service as uploads
from app.modules.workspaces.models import Organization
from app.services import checks

After = tuple[datetime, uuid.UUID] | None
SOMEDAY = datetime(9999, 1, 1, tzinfo=UTC)  # sorts work without a date behind everything else
PROJECT_OVER = "published", "archived"
CLIP_OVER = "approved", "rejected"
CLIP_S = 5, 300  # shortest and longest clip
JOINED_S = 1200  # clips joined into one
SPEC_FIELDS = ("format", "captions", "captions_language", "caption_style", "hook", "hook_text", "hook_style", "progress_bar", "jump_cuts", "zoom",
               "cover_intro", "tease", "replay", "beat", "beat_track", "cover_text", "crop", "crop_moves",
               "cover_time", "cover_picture")
STATE_FIELDS = ("words", "llm", "hook_custom", "caption_custom", "crop_at", "crop_path", "translation", "cues",
                "crop_people", "caption_note", "caption_error", "llm_error", "sound")  # what else it takes to go on from an older version


def _visible(ctx: Context, model: type) -> Select:
    return select(model).where(model.client_id.in_(clients.visible_ids(ctx)))


def load(s: TenantSession, ctx: Context, model: type, row_id: uuid.UUID, name: str, lock: bool = False) -> Any:
    q = _visible(ctx, model).where(model.id == row_id)
    row = s.scalar(q.with_for_update() if lock else q)
    if row is None:
        raise ApiError(404, "not_found", f"This {name} was not found.")
    return row


def _day(moment: Any) -> Any:
    """The day in the workspace's time zone. Row security leaves only the one workspace to choose from."""
    return cast(func.timezone(select(Organization.timezone).scalar_subquery(), moment), Date)


def _page(q: Select, model: type, limit: int, after: After, find: str | None = None,
          made_on: date | None = None, **filters: Any) -> Select:
    """The newest first."""
    if made_on:
        q = q.where(_day(model.created_at) == made_on)
    if find:
        q = q.where(getattr(model, "name" if model is ContentProject else "title").icontains(find, autoescape=True))
    for column, value in filters.items():
        if value is not None:
            q = q.where(getattr(model, column) == value)
    if after:
        made, last = after
        q = q.where((model.created_at < made) | (model.created_at == made) & (model.id < last))
    return q.order_by(model.created_at.desc(), model.id.desc()).limit(limit)


# ---------------------------------------------------------------- projects
def due_key(row: ContentProject) -> datetime:
    return row.due_at or SOMEDAY


def projects(ctx: Context, limit: int, after: After, mine: bool = False, by_due: bool = False, **filters: Any
             ) -> list[ContentProject]:
    """The newest first, or the most urgent first."""
    q = _visible(ctx, ContentProject)
    if mine:
        q = q.where(ContentProject.owner_membership_id == ctx.membership_id)
    q = _page(q, ContentProject, limit, None if by_due else after, **filters)
    if by_due:
        due = func.coalesce(ContentProject.due_at, SOMEDAY)
        q = q.order_by(None).order_by(due, ContentProject.id)
        if after:
            q = q.where((due > after[0]) | (due == after[0]) & (ContentProject.id > after[1]))
    with ctx.session() as s:
        return list(s.scalars(q))


def project(ctx: Context, project_id: uuid.UUID) -> ContentProject:
    with ctx.session() as s:
        return load(s, ctx, ContentProject, project_id, "project")


def counts(ctx: Context, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int, int]]:
    """(videos, clips, finished clips) of each project."""
    with ctx.session() as s:
        videos = dict(s.execute(select(SourceVideo.project_id, func.count()).where(
            SourceVideo.project_id.in_(project_ids), SourceVideo.live_id.is_(None)).group_by(SourceVideo.project_id)).all())
        clips = {p: (n, ready) for p, n, ready in s.execute(
            select(Clip.project_id, func.count(), func.count().filter(Clip.render_status == "ready"))
            .where(Clip.project_id.in_(project_ids)).group_by(Clip.project_id))}
    return {p: (videos.get(p, 0), *clips.get(p, (0, 0))) for p in project_ids}


def latest_jobs(ctx: Context, subject_ids: list[uuid.UUID]) -> dict[uuid.UUID, jobs.Job]:
    with ctx.session() as s:
        return jobs.latest(s, subject_ids)


def _check_links(s: TenantSession, row: ContentProject, values: dict) -> None:
    """The person must work on this client, and the campaign must be this client's. What stays the same is not checked
    again: someone may have left the client since."""
    if values.get("owner_membership_id") != row.owner_membership_id:
        clients.check_staff(s, row.client_id, values.get("owner_membership_id"))
    campaign = values.get("campaign_id")
    if campaign and campaign != row.campaign_id and s.scalar(select(Campaign.id).where(
            Campaign.id == campaign, Campaign.client_id == row.client_id)) is None:
        raise ApiError(404, "not_found", "This client has no such campaign.")


def _tell_owner(s: TenantSession, ctx: Context, row: ContentProject, before: uuid.UUID | None) -> None:
    if row.owner_membership_id != before:
        notifications.given(s, ctx, row.owner_membership_id, row.client_id, f"the project “{row.name}”", f"projects/{row.id}")


def create_project(ctx: Context, brand_id: uuid.UUID, values: dict) -> ContentProject:
    with ctx.session() as s:
        brand = brands.load(s, ctx, brand_id)
        row = ContentProject(client_id=brand.client_id, brand_id=brand.id)
        _check_links(s, row, values)
        for k, v in values.items():
            setattr(row, k, v)
        s.add(row)
        s.flush()
        record(s, ctx, "project.created", "project", row.id, client_id=row.client_id, name=row.name)
        _tell_owner(s, ctx, row, None)
        return row


def change_project(ctx: Context, project_id: uuid.UUID, values: dict) -> ContentProject:
    with ctx.session() as s:
        row = load(s, ctx, ContentProject, project_id, "project", lock=True)
        _check_links(s, row, values)
        before = row.owner_membership_id
        for k, v in values.items():
            setattr(row, k, v)
        _tell_owner(s, ctx, row, before)
        if "stage" in values:
            s.flush()
            review.follow(s, row.id)  # clips in review decide where their project stands
        record(s, ctx, "project.changed", "project", row.id, client_id=row.client_id, fields=sorted(values))
        return row


# ---------------------------------------------------------------- source videos
def sources(ctx: Context, limit: int, after: After, **filters: Any) -> list[SourceVideo]:
    with ctx.session() as s:
        return list(s.scalars(_page(_visible(ctx, SourceVideo).where(SourceVideo.live_id.is_(None)), SourceVideo, limit, after, **filters)))


def source(ctx: Context, source_id: uuid.UUID) -> SourceVideo:
    with ctx.session() as s:
        return load(s, ctx, SourceVideo, source_id, "video")


def takes_videos(s: TenantSession, ctx: Context, project_id: uuid.UUID) -> ContentProject:
    """The project, if videos can be added to it now."""
    project = load(s, ctx, ContentProject, project_id, "project")
    billing.need(s, "processing_minutes", 0.01)  # a video's length is known when the worker opens it, and checked there
    client = clients.load(s, ctx, project.client_id)
    if client.status == "archived":
        raise ApiError(409, "wrong_state", "This client is archived.")
    if client.rights_attested_at is None:
        raise ApiError(409, "rights_missing", "First confirm that this client allows you to use their videos.")
    return project


def add_row(s: TenantSession, ctx: Context, project: ContentProject, name: str, title: str | None, options: dict,
            job: str = "ingest", notes: dict | None = None, **values: Any) -> SourceVideo:
    """The search for its best moments is queued."""
    kit = s.scalar(select(Brand.kit).where(Brand.id == project.brand_id))
    chosen = {k: kit[k] for k in ("formats", "caption_style", "ranking") if kit.get(k)} | project.options | options
    row = SourceVideo(client_id=project.client_id, project_id=project.id, origin_name=name,
                      title=title or PurePath(name).stem[:100], engine_meta={"options": chosen, **(notes or {})}, created_by=ctx.user_id,
                      **values)
    s.add(row)
    s.flush()
    jobs.enqueue(s, job, row.client_id, row.id)
    record(s, ctx, "source.added", "source", row.id, client_id=row.client_id, title=row.title)
    return row


def add_source(ctx: Context, project_id: uuid.UUID, upload_id: uuid.UUID, title: str | None, options: dict
               ) -> SourceVideo:
    """An uploaded file becomes a video of this project."""
    with ctx.session() as s:
        project = takes_videos(s, ctx, project_id)
        upload = uploads.take(s, ctx, upload_id)
        if upload.client_id != project.client_id:
            raise ApiError(409, "wrong_state", "This file was uploaded for another client.")
        return add_row(s, ctx, project, upload.name, title, options, origin="upload", object_key=upload.object_key,
                    bytes=upload.bytes)


def add_from_drive(s: TenantSession, ctx: Context, project_id: uuid.UUID, file_id: str, name: str, ext: str, size: int
                   ) -> SourceVideo:
    """Its place in storage is taken now and counts for the plan. The worker fills it before it looks for moments."""
    project = takes_videos(s, ctx, project_id)
    billing.need(s, "storage_gb", size / billing.GB)
    return add_row(s, ctx, project, name, None, {}, origin="drive", drive_file_id=file_id, bytes=size,
                object_key=storage.new_key(ctx.org_id, project.client_id, "source", ext))


def add_from_link(ctx: Context, project_id: uuid.UUID, url: str, title: str | None, options: dict) -> SourceVideo:
    """The worker downloads it. Its length and size are known only then, and checked for the plan there."""
    if not get_settings().video_links:
        raise ApiError(503, "not_configured", "Videos from links are not switched on for this server.")
    with ctx.session() as s:
        project = takes_videos(s, ctx, project_id)
        billing.need(s, "storage_gb", 0)
        # Locked, so that the same link can't be added twice at once
        s.scalar(select(ContentProject.id).where(ContentProject.id == project_id).with_for_update())
        if s.scalar(select(SourceVideo.id).where(SourceVideo.project_id == project_id, SourceVideo.origin == "url",
                                                 SourceVideo.origin_name == url)):
            raise ApiError(409, "wrong_state", "This link is in this project already.")
        return add_row(s, ctx, project, url, title or "Video from a link", options, origin="url",
                       notes={"named": title is not None},
                       object_key=storage.new_key(ctx.org_id, project.client_id, "source", ".mp4"))


def delete_source(ctx: Context, source_id: uuid.UUID) -> None:
    """With its clips. Their files follow within a minute: the database notes them in unused_files."""
    with ctx.session() as s:
        row = load(s, ctx, SourceVideo, source_id, "video", lock=True)
        moments = select(SourceVideo.id).where(SourceVideo.live_id == row.id)
        clip_ids = list(s.scalars(select(Clip.id).where((Clip.source_id == row.id) | Clip.source_id.in_(moments)).with_for_update()))
        jobs.forget(s, [row.id, *clip_ids])
        record(s, ctx, "source.deleted", "source", row.id, client_id=row.client_id, title=row.title,
               clips=len(clip_ids))
        s.delete(row)
        s.flush()
        review.follow(s, row.project_id)


def expire_sources() -> int:
    """Remove the files of source videos that are older than their workspace keeps them. Finished clips stay."""
    done = 0
    for org_id in workspaces_from("system_orgs_with_old_sources"):
        with tenant_session(org_id) as s:
            days = s.scalar(select(Organization.retention_days))
            old = select(SourceVideo).where(SourceVideo.object_key.is_not(None), SourceVideo.created_at < jobs.days_ago(days))
            for row in s.scalars(old.limit(200).with_for_update(skip_locked=True)):
                clip_ids = select(Clip.id).where(Clip.source_id == row.id)
                if jobs.unfinished(s, row.id, clip_ids):
                    continue
                row.object_key, row.status = None, "expired"
                s.execute(update(Clip).where(Clip.source_id == row.id).values(WITHOUT_WORK_COPY))
                done += 1
    return done


# ---------------------------------------------------------------- clips
def _clips(ctx: Context) -> Select:
    return (_visible(ctx, Clip).outerjoin(ClipVersion, ClipVersion.id == Clip.current_version_id)
            .add_columns(ClipVersion))


def clip_list(ctx: Context, limit: int, after: After, mine: bool = False, unplanned: bool = False, **filters: Any
              ) -> list[tuple[Clip, ClipVersion | None]]:
    q = _page(_clips(ctx), Clip, limit, after, **filters)
    if mine:
        q = q.where(Clip.editor_membership_id == ctx.membership_id)
    if unplanned:
        q = q.where(~select(Post.id).where(Post.clip_id == Clip.id, Post.status != "cancelled").exists())
    with ctx.session() as s:
        return [tuple(r) for r in s.execute(q)]


def assign(ctx: Context, clip_id: uuid.UUID, values: dict) -> None:
    """Who does this clip, and until when."""
    with ctx.session() as s:
        row = load(s, ctx, Clip, clip_id, "clip", lock=True)
        new = values.get("editor_membership_id")
        given = new if new != row.editor_membership_id else None
        clients.check_staff(s, row.client_id, given)
        for k, v in values.items():
            setattr(row, k, v)
        record(s, ctx, "clip.assigned", "clip", row.id, client_id=row.client_id, title=row.title,
               member=str(row.editor_membership_id or ""))
        notifications.given(s, ctx, given, row.client_id, f"the clip “{row.title}”" if row.title else "a clip",
                            f"projects/{row.project_id}?clip={row.id}", clip_id=row.id)


def my_work(ctx: Context, limit: int) -> tuple[list[ContentProject], list[tuple[Clip, ClipVersion | None, datetime | None]]]:
    """Unfinished projects this member leads, and unfinished clips given to them, each the most urgent first. A clip
    without its own date is due with its project."""
    with ctx.session() as s:
        projects = s.scalars(_visible(ctx, ContentProject).where(
            ContentProject.owner_membership_id == ctx.membership_id, ContentProject.stage.not_in(PROJECT_OVER))
            .order_by(func.coalesce(ContentProject.due_at, SOMEDAY), ContentProject.id).limit(limit)).all()
        due = func.coalesce(Clip.due_at, ContentProject.due_at)
        clips = s.execute(_clips(ctx).join(ContentProject, ContentProject.id == Clip.project_id).add_columns(due).where(
            Clip.editor_membership_id == ctx.membership_id, Clip.review_status.not_in(CLIP_OVER),
            ContentProject.stage != "archived")
            .order_by(func.coalesce(due, SOMEDAY), Clip.id).limit(limit)).all()
    return list(projects), [tuple(r) for r in clips]


def clip(ctx: Context, clip_id: uuid.UUID) -> tuple[Clip, ClipVersion | None]:
    with ctx.session() as s:
        row = s.execute(_clips(ctx).where(Clip.id == clip_id)).one_or_none()
    if row is None:
        raise ApiError(404, "not_found", "This clip was not found.")
    return tuple(row)


def clips_by_id(ctx: Context, clip_ids: list[uuid.UUID]) -> list[tuple[Clip, ClipVersion | None]]:
    with ctx.session() as s:
        return [tuple(r) for r in s.execute(_clips(ctx).where(Clip.id.in_(clip_ids)))]


def dashboard(ctx: Context, days: int = 14, rows: int = 6) -> dict:
    """Numbers for the first page. `_visible` keeps them to the clients of this member, like the lists."""
    def number(s: TenantSession, model: type, *where: Any) -> int:
        return s.scalar(select(func.count()).select_from(_visible(ctx, model).where(*where).subquery()))

    with ctx.session() as s:
        today = s.scalar(select(_day(func.now())))
        start = today - timedelta(days=days - 1)
        made = _day(Clip.created_at)
        mine = Clip.client_id.in_(clients.visible_ids(ctx))
        # The first condition lets the database skip old rows; the second one is exact
        by_day = dict(s.execute(select(made, func.count()).where(
            mine, Clip.created_at > func.now() - timedelta(days=days + 1), made >= start).group_by(made)).all())
        stages = dict(s.execute(select(ContentProject.stage, func.count()).where(
            ContentProject.client_id.in_(clients.visible_ids(ctx))).group_by(ContentProject.stage)).all())
        return {
            "clients": s.scalar(select(func.count()).select_from(clients.Client).where(
                clients.Client.id.in_(clients.visible_ids(ctx)), clients.Client.status != "archived")),
            "videos": number(s, SourceVideo), "videos_failed": number(s, SourceVideo, SourceVideo.status == "failed"),
            "clips_ready": number(s, Clip, Clip.render_status == "ready"),
            "clips_failed": number(s, Clip, Clip.render_status == "failed"),
            "to_review": number(s, Clip, Clip.review_status == "internal_review"),
            "stages": stages,
            "clips_by_day": [(d, by_day.get(d, 0)) for d in (start + timedelta(days=i) for i in range(days))],
            "due": list(s.scalars(_visible(ctx, ContentProject).where(
                ContentProject.due_at.is_not(None), ContentProject.stage.not_in(("published", "archived")))
                .order_by(ContentProject.due_at, ContentProject.id).limit(rows))),
            "recent_clips": [tuple(r) for r in s.execute(_page(_clips(ctx), Clip, rows, None, render_status="ready"))]}


def versions(ctx: Context, clip_id: uuid.UUID) -> list[ClipVersion]:
    with ctx.session() as s:
        load(s, ctx, Clip, clip_id, "clip")
        return list(s.scalars(select(ClipVersion).where(ClipVersion.clip_id == clip_id)
                              .order_by(ClipVersion.version.desc())))


def version(ctx: Context, clip_id: uuid.UUID, number: int | None) -> tuple[Clip, ClipVersion]:
    """One finished version, the current one by default."""
    with ctx.session() as s:
        row = load(s, ctx, Clip, clip_id, "clip")
        found = s.scalar(select(ClipVersion).where(ClipVersion.clip_id == clip_id, ClipVersion.version == number
                                                   if number else ClipVersion.id == row.current_version_id))
    if found is None:
        raise ApiError(404, "not_found", "This clip has no such finished version.")
    return row, found


def check(ctx: Context, clip_id: uuid.UUID) -> tuple[int, list[dict]]:
    """What a person should look at before the newest finished version goes out."""
    row, current = version(ctx, clip_id, None)
    joined = bool(joined_of(row))  # it shows what its parts show, and its times are its own
    with ctx.session() as s:
        brand = s.scalar(select(Brand).join(ContentProject, ContentProject.brand_id == Brand.id)
                         .where(ContentProject.id == row.project_id))
        source = s.get(SourceVideo, row.source_id)
        required = campaigns.required_words(s, row.project_id)
        others = select(Clip).where(Clip.id != row.id, Clip.client_id == row.client_id, Clip.format == row.format,
                                    Clip.review_status != "rejected", ~Clip.engine_meta.has_key("compilation_of"))
        shared = func.least(Clip.end_s, row.end_s) - func.greatest(Clip.start_s, row.start_s)
        twin = None if joined else s.scalar(others.where(Clip.source_id == row.source_id, shared > 0.5 * func.least(
            Clip.end_s - Clip.start_s, row.end_s - row.start_s)).order_by(shared.desc()).limit(1))
        same_title = s.scalar(select(others.where(func.lower(Clip.title) == (row.title or "").lower()).exists()))
    return current.version, checks.find(
        row.engine_meta, start=row.start_s, end=row.end_s, title=row.title or "", copy=current.copy, voice=brand.voice,
        rights=source.engine_meta.get("rights"), required=required,
        older_look=current.brand_kit_version is not None and current.brand_kit_version < brand.kit_version,
        same_moment=(twin.title or "another clip") if twin else None, same_title=same_title and twin is None)


def editing(ctx: Context, clip_id: uuid.UUID) -> dict:
    """Everything the clip editor starts from."""
    with ctx.session() as s:
        row = load(s, ctx, Clip, clip_id, "clip")
        source = s.get(SourceVideo, row.source_id)
        current = s.get(ClipVersion, row.current_version_id) if row.current_version_id else None
        picture = _picture(s, clip_id, row.engine_meta.get("cover_picture"))
    meta, joined = row.engine_meta, bool(joined_of(row))
    return {
        "version": current.version if current else 0, "title": row.title, "caption": meta.get("caption_custom"),
        "hook": meta.get("hook_custom") or meta.get("hook_text") if meta.get("hook", True) else None,
        "cover_text": meta.get("cover_text"), "cover_time": meta.get("cover_time"),
        "cover_picture": picture and {"id": picture.id, "key": picture.object_key},
        "start_s": row.start_s, "end_s": row.end_s, "format": row.format,
        "crop": meta.get("crop"), "crop_at": meta.get("crop_at"),
        "crop_moves": meta.get("crop_moves") or [], "crop_path": meta.get("crop_path") or [],
        "crop_people": meta.get("crop_people") or 0,
        "lines": captions.lines((_translation(meta) or meta.get("words") or {}).get("items") or []),
        "effects": pipeline.job_options({"meta": {"options": meta}}),
        "source": {"available": source.object_key is not None and not joined, "joined": joined, "duration_s": source.duration_s, "width": source.width,
                   "height": source.height},
        "work_copy": {"video": row.work_key, "strip": row.strip_key, "start_s": row.work_start_s,
                      "end_s": row.work_end_s} if row.work_key else None}


def joined_of(row: Clip) -> list[dict]:
    """The versions that this clip was made of, if it was not cut out of a video."""
    return row.engine_meta.get("compilation_of") or []


def join(ctx: Context, clip_ids: list[uuid.UUID], title: str | None) -> uuid.UUID:
    """One longer video out of finished clips, as a new clip. They stay as they are."""
    with ctx.session() as s:
        billing.need_open(s)
        parts = []
        for clip_id in clip_ids:
            row = load(s, ctx, Clip, clip_id, "clip")
            current = s.get(ClipVersion, row.current_version_id) if row.current_version_id else None
            if current is None or joined_of(row):
                raise ApiError(409, "wrong_state", f"“{row.title or 'A clip'}” can't be joined, because it "
                               + ("is not finished." if current is None else "was made of other clips itself."))
            parts.append((row, current))
        first, version = parts[0]
        if any(row.project_id != first.project_id for row, _ in parts):
            raise ApiError(422, "invalid", "Only clips of the same project can be joined.")
        length = sum(v.duration_s for _, v in parts)
        if length > JOINED_S:
            raise ApiError(422, "invalid", f"Together they can be up to {JOINED_S // 60} minutes long.")
        new = Clip(id=uuid.uuid4(), client_id=first.client_id, project_id=first.project_id, source_id=first.source_id,
                   format=first.format, title=title or f"{(first.title or 'Clips')[:85]} | Best moments", start_s=0, end_s=length,
                   score=max((row.score or 0 for row, _ in parts), default=None), engine_meta={
                       "format": first.format, "title_locked": True, "hook": False, "captions": first.engine_meta.get("captions", True),
                       "compilation_of": [{"clip": str(row.id), "version": str(v.id)} for row, v in parts],
                       "source": first.engine_meta.get("source"), "source_info": first.engine_meta.get("source_info"),
                       "llm": {k: v for k, v in (first.engine_meta.get("llm") or {}).items()
                               if k in ("search_phrases", "hashtags", "keywords")}})
        s.add(new)
        s.flush()
        jobs.enqueue(s, "render", new.client_id, new.id)
        record(s, ctx, "clip.joined", "clip", new.id, client_id=new.client_id, title=new.title, clips=len(parts))
        review.follow(s, new.project_id)
        return new.id


def _picture(s: TenantSession, clip_id: uuid.UUID, picture_id: Any) -> ClipPicture | None:
    return s.scalar(select(ClipPicture).where(ClipPicture.id == uuid.UUID(str(picture_id)), ClipPicture.clip_id == clip_id)
                    ) if picture_id else None


def add_picture(ctx: Context, clip_id: uuid.UUID, data: bytes) -> ClipPicture:
    """For the cover. Nothing changes until a new version uses it."""
    with ctx.session() as s:
        billing.need_open(s)
        client_id = load(s, ctx, Clip, clip_id, "clip").client_id
    check_cover(data)
    key = storage.new_key(ctx.org_id, client_id, "cover", ".jpg")
    storage.put_bytes(key, data, "image/jpeg")
    try:
        with ctx.session() as s:
            load(s, ctx, Clip, clip_id, "clip")
            if s.scalar(select(func.count()).select_from(ClipPicture).where(ClipPicture.clip_id == clip_id)) >= 50:
                raise ApiError(409, "too_many", "This clip has 50 cover pictures already.")
            s.add(new := ClipPicture(id=uuid.uuid4(), clip_id=clip_id, object_key=key))
            return new
    except BaseException:
        storage.delete(key)
        raise


def delete_clip(ctx: Context, clip_id: uuid.UUID) -> None:
    with ctx.session() as s:
        row = load(s, ctx, Clip, clip_id, "clip", lock=True)
        jobs.forget(s, [row.id])
        record(s, ctx, "clip.deleted", "clip", row.id, client_id=row.client_id, title=row.title)
        s.delete(row)
        s.flush()
        review.follow(s, row.project_id)


WITHOUT_WORK_COPY = dict.fromkeys(("work_key", "strip_key", "work_start_s", "work_end_s"))


def _translation(meta: dict) -> dict | None:
    """The captions in the language that they are shown in, when that isn't the spoken one."""
    found = meta.get("translation")
    return found if found and found["to"] == meta.get("captions_language") else None


def _notes(changes: dict) -> dict:
    """An edit in the names the engine keeps in `meta`."""
    out = {k: changes[k] for k in ("captions", "captions_language", "caption_style", "progress_bar", "jump_cuts", "zoom", "cover_intro",
                                   "tease", "replay", "beat", "cover_time", "crop", "crop_moves") if k in changes}
    if "title" in changes:
        out["title_locked"] = True
    if "caption" in changes:
        out["caption_custom"] = changes["caption"]
    if "hook" in changes:
        out |= {"hook": bool(changes["hook"]), "hook_custom": changes["hook"] or None}
    if "cover_picture" in changes:
        out["cover_picture"] = changes["cover_picture"] and str(changes["cover_picture"])
    elif changes.get("cover_time") is not None:
        out["cover_picture"] = None  # the moment that was chosen last counts
    if "cover_text" in changes:
        out["cover_text"] = changes["cover_text"] or None
    if changes.get("rewrite"):
        out["llm_refresh"] = True
    return out


def _trim(row: Clip, source: SourceVideo, changes: dict, notes: dict) -> None:
    start, end = changes.get("start_s", row.start_s), changes.get("end_s", row.end_s)
    shortest, longest = CLIP_S
    if not (shortest <= end - start <= longest) or end > (source.duration_s or 0) + 0.05:
        raise ApiError(422, "invalid", f"A clip must be {shortest} to {longest} seconds long and end before the video.",
                       fields={"end_s" if "end_s" in changes else "start_s": "not possible"})
    if start != row.start_s:  # moments that were found are counted from the old start
        moved = row.start_s - start
        llm = dict(row.engine_meta.get("llm") or {})
        if llm.get("payoff_second") is not None:
            notes["llm"] = llm | {"payoff_second": llm["payoff_second"] + moved}
        if "cover_time" not in changes and row.engine_meta.get("cover_time") is not None:
            notes["cover_time"] = max(0.0, row.engine_meta["cover_time"] + moved)
    row.start_s, row.end_s = start, end


def _correct(row: Clip, source: SourceVideo, found: list[dict]) -> dict:
    """The words the engine will show, out of corrected lines. They belong to the language that was shown."""
    before = 0.0
    for line in found:
        if not (before - 0.001 <= line["start_s"] < line["end_s"] <= (source.duration_s or 0) + 0.05):
            raise ApiError(422, "invalid", "Caption lines must follow each other and end before the video does.",
                           fields={"lines": "not in order"})
        before = line["end_s"]
    if kept := _translation(row.engine_meta):
        return {"translation": kept | {"items": captions.words(kept["items"], found)}}
    kept = row.engine_meta.get("words") or {"from": row.start_s, "to": row.end_s, "items": []}
    # An older translation was made from other words
    return {"words": kept | {"items": captions.words(kept["items"], found)}, "translation": None}


def _to_edit(s: TenantSession, ctx: Context, clip_id: uuid.UUID, base_version: int) -> tuple[Clip, ClipVersion | None]:
    """The clip and its current version, if that is the one this person saw, and nothing is at work on it."""
    row = load(s, ctx, Clip, clip_id, "clip", lock=True)
    current = s.get(ClipVersion, row.current_version_id) if row.current_version_id else None
    if (current.version if current else 0) != base_version:
        raise ApiError(409, "version_changed", "There is a newer version of this clip. Reload it first.")
    if row.render_status in ("queued", "rendering") or jobs.unfinished(s, row.id):
        raise ApiError(409, "wrong_state", "This clip is being made. Wait until it is ready, or stop the job.")
    return row, current


def _start_over(s: TenantSession, row: Clip) -> None:
    """Whatever was asked or decided was about the version before."""
    review.close_requests(s, row.id, "superseded")
    review.set_clip(s, row, "draft")


def restore(ctx: Context, clip_id: uuid.UUID, base_version: int, number: int) -> None:
    """An older version becomes the newest one, with the same video. Also the way back from an edit that failed."""
    with ctx.session() as s:
        row, current = _to_edit(s, ctx, clip_id, base_version)
        old = s.scalar(select(ClipVersion).where(ClipVersion.clip_id == clip_id, ClipVersion.version == number))
        if old is None:
            raise ApiError(404, "not_found", "This clip has no such finished version.")
        if old.id == row.current_version_id and row.render_status == "ready":
            raise ApiError(409, "wrong_state", "This is already the newest version.")
        jobs.forget(s, [row.id])  # a failed one could otherwise be tried again, and would replace this
        spec = old.edit_spec
        row.title, row.start_s, row.end_s = spec.get("title") or row.title, spec["start_s"], spec["end_s"]
        row.engine_meta = row.engine_meta | {k: spec.get(k) for k in (*SPEC_FIELDS, *STATE_FIELDS)} | {"title_locked": True}
        row.engine_status, row.render_status, row.error = "awaiting_approval", "ready", None
        _add_version(s, ctx, row, old, current.version + 1, old.edit_spec, old.copy)
        _start_over(s, row)
        row.updated_at = datetime.now(UTC)
        record(s, ctx, "clip.restored", "clip", row.id, client_id=row.client_id, version=number)


def edit(ctx: Context, clip_id: uuid.UUID, base_version: int, changes: dict) -> None:
    with ctx.session() as s:
        billing.need_open(s)
        row, current = _to_edit(s, ctx, clip_id, base_version)
        notes = _notes(changes)
        if "title" in changes:
            row.title = changes["title"]
        only_texts = set(changes) <= {"title", "caption"} and row.render_status == "ready" and current is not None
        if only_texts:
            row.engine_meta = row.engine_meta | notes
            _new_texts(s, ctx, row, current)
        else:
            source = s.get(SourceVideo, row.source_id)
            if joined_of(row):
                raise ApiError(409, "wrong_state", "This clip is made of other clips, so only the title and the caption can be "
                                                   "changed. Change the clips and join them again.")
            if source.object_key is None:
                raise ApiError(409, "source_expired", "The original video is no longer stored, so only the title and "
                                                      "the caption can be changed.")
            if {"start_s", "end_s"} & set(changes):
                _trim(row, source, changes, notes)
            if changes.get("cover_picture") and _picture(s, clip_id, changes["cover_picture"]) is None:
                raise ApiError(422, "invalid", "This picture does not belong to this clip.", fields={"cover_picture": "not found"})
            if "lines" in changes:
                notes |= _correct(row, source, changes["lines"])
            row.engine_meta = row.engine_meta | notes
            row.engine_status = row.render_status = "queued"
            row.error = None
            jobs.enqueue(s, "render", row.client_id, row.id, key=f"render:{row.id}:{uuid.uuid4()}")
        _start_over(s, row)
        row.updated_at = datetime.now(UTC)
        record(s, ctx, "clip.edited", "clip", row.id, client_id=row.client_id, base_version=base_version,
               fields=sorted(changes))


def content_hash(spec: dict, copy: dict, video_sha256: bytes) -> bytes:
    """What an approval is for: the picture, the texts and the settings together."""
    text = json.dumps([spec, copy], sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(text + b"\0" + video_sha256).digest()


def _new_texts(s: TenantSession, ctx: Context, row: Clip, current: ClipVersion) -> None:
    """The same video with other texts."""
    brand = s.scalar(select(Brand).join(ContentProject, ContentProject.brand_id == Brand.id)
                     .where(ContentProject.id == row.project_id))
    with use(EngineContext(get_settings(), None, brands.preferences(brand), None)):
        copy = pipeline.post_package(row.title or "", row.engine_meta, campaigns.required_words(s, row.project_id))
    spec = current.edit_spec | {"title": row.title, "caption_custom": row.engine_meta.get("caption_custom")}
    _add_version(s, ctx, row, current, current.version + 1, spec, copy)


def _add_version(s: TenantSession, ctx: Context, row: Clip, video: ClipVersion, number: int, spec: dict, copy: dict
                 ) -> None:
    """A version with the finished video of another one."""
    new = ClipVersion(id=uuid.uuid4(), created_by=ctx.user_id, version=number, copy=copy, edit_spec=spec,
                      content_hash=content_hash(spec, copy, video.video_sha256),
                      **{k: getattr(video, k) for k in ("clip_id", "brand_kit_version", "video_key", "video_sha256",
                                                        "cover_key", "bytes", "duration_s", "width", "height")})
    s.add(new)
    s.flush()
    row.current_version_id = new.id


# ---------------------------------------------------------------- for the worker
def save_render(s: TenantSession, clip_id: uuid.UUID, meta: dict, **values: Any) -> None:
    """The next version of a clip, out of a finished render."""
    row = s.scalar(select(Clip).where(Clip.id == clip_id).with_for_update())
    last = s.scalar(select(ClipVersion.version).where(ClipVersion.clip_id == clip_id)
                    .order_by(ClipVersion.version.desc()).limit(1))
    spec = {k: meta.get(k) for k in (*SPEC_FIELDS, *STATE_FIELDS)} | {
        "title": row.title, "start_s": row.start_s, "end_s": row.end_s}
    new = ClipVersion(id=uuid.uuid4(), clip_id=clip_id, version=(last or 0) + 1, edit_spec=spec,
                      content_hash=content_hash(spec, values["copy"], values["video_sha256"]), **values)
    s.add(new)
    s.flush()
    s.execute(update(Clip).where(Clip.id == clip_id).values(current_version_id=new.id))
