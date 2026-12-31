from __future__ import annotations

import time
import uuid
from datetime import date, datetime
from typing import Annotated, Literal, get_args
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, Query, Response

from app.config import get_settings
from app.core import storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.paging import after, marker
from app.modules.clients import service as clients
from app.modules.content import live, service
from app.modules.content.schemas import (Assignment, CheckList, ClipOut, ClipPage, Dashboard, Join, Picture, DayCount, Editing,
                                         Effects, LinksAllowed, LiveOut, LiveState, Media, MomentClip, MomentOut, NewLink, NewProject, NewSource,
                                         NewStream, NewVersion, Options, Part, ProjectOut, ProjectPage, ProjectPatch, SourceOut, Restore, ReviewStatus, SourcePage, Stage,
                                         StageCount, Task, VersionList, VersionOut, WorkList)
from app.modules.workspaces.deps import require
from app.services import subtitles

router = APIRouter(prefix="/orgs/{org_id}", tags=["content"])
# Client-side people see work when it is sent to them for review (stage 4), not here
See = Annotated[Context, Depends(require("sources.create", "review.internal"))]
Make = Annotated[Context, Depends(require("sources.create"))]
Edit = Annotated[Context, Depends(require("clips.edit"))]
Limit = Annotated[int, Query(ge=1, le=100)]
Find = Annotated[str | None, Query(max_length=100)]  # part of the name


def _next(rows: list, limit: int) -> str | None:
    return marker(rows[limit - 1].created_at, rows[limit - 1].id) if len(rows) > limit else None


SHOWN_SPEC = (*service.SPEC_FIELDS, "title", "start_s", "end_s")


def _progress(meta: dict) -> list:
    return (meta.get("progress") or {}).get("stages") or []


# ---------------------------------------------------------------- projects
def _projects(ctx: Context, found: list) -> list[ProjectOut]:
    counts = service.counts(ctx, [p.id for p in found])
    people = clients.names(ctx, [p.owner_membership_id for p in found])
    return [_project(p, people.get(p.owner_membership_id), *counts[p.id]) for p in found]


def _project(p, owner: dict | None, videos: int, clips: int, clips_ready: int) -> ProjectOut:
    return ProjectOut(videos=videos, clips=clips, clips_ready=clips_ready,
                      id=p.id, client_id=p.client_id, brand_id=p.brand_id, name=p.name, stage=p.stage, due_at=p.due_at,
                      owner=owner, campaign_id=p.campaign_id, options=Options(**p.options), created_at=p.created_at)


@router.get("/projects")
def list_projects(ctx: See, client_id: uuid.UUID | None = None, stage: Stage | None = None, q: Find = None,
                  campaign_id: uuid.UUID | None = None, mine: bool = False, sort: Literal["newest", "due"] = "newest",
                  cursor: str | None = None, limit: Limit = 50) -> ProjectPage:
    """`mine`: only those this person leads."""
    rows = service.projects(ctx, limit + 1, after(cursor, datetime), client_id=client_id, stage=stage, find=q,
                            campaign_id=campaign_id, mine=mine, by_due=sort == "due")
    more = _next(rows, limit)
    if more and sort == "due":
        more = marker(service.due_key(rows[limit - 1]), rows[limit - 1].id)
    return ProjectPage(items=_projects(ctx, rows[:limit]), next_cursor=more)


@router.post("/projects", status_code=201)
def create_project(body: NewProject, ctx: Make) -> ProjectOut:
    made = service.create_project(ctx, body.brand_id, {
        "name": body.name, "stage": body.stage, "due_at": body.due_at, "owner_membership_id": body.owner_id,
        "campaign_id": body.campaign_id,
        "options": body.options.model_dump(exclude_none=True)})
    return _projects(ctx, [made])[0]


@router.get("/projects/{project_id}")
def get_project(project_id: uuid.UUID, ctx: See) -> ProjectOut:
    return _projects(ctx, [service.project(ctx, project_id)])[0]


@router.patch("/projects/{project_id}")
def change_project(project_id: uuid.UUID, body: ProjectPatch, ctx: Make) -> ProjectOut:
    values = {k: getattr(body, k) for k in body.model_fields_set}
    for required in ("name", "stage", "options"):  # only the date and the owner can be emptied
        if values.get(required, "") is None:
            del values[required]
    if "owner_id" in values:
        values["owner_membership_id"] = values.pop("owner_id")
    if "options" in values:
        values["options"] = body.options.model_dump(exclude_none=True)
    return _projects(ctx, [service.change_project(ctx, project_id, values)])[0]


# ---------------------------------------------------------------- my work, dashboard
@router.get("/work")
def my_work(ctx: See, limit: Limit = 100) -> WorkList:
    """What this person has to do, across all clients."""
    projects, clips = service.my_work(ctx, limit)
    tasks = [Task(due_at=p.due_at, project=p) for p in _projects(ctx, projects)]
    tasks += [Task(due_at=due, clip=c) for c, (*_, due) in zip(clips_out(ctx, [r[:2] for r in clips]), clips, strict=True)]
    return WorkList(items=sorted(tasks, key=lambda t: t.due_at or service.SOMEDAY)[:limit])


@router.get("/dashboard")
def get_dashboard(ctx: See) -> Dashboard:
    found = service.dashboard(ctx)
    return Dashboard(**found | {
        "stages": [StageCount(stage=stage, projects=found["stages"].get(stage, 0)) for stage in get_args(Stage)],
        "clips_by_day": [DayCount(day=d, clips=n) for d, n in found["clips_by_day"]],
        "due": _projects(ctx, found["due"]), "recent_clips": clips_out(ctx, found["recent_clips"])})


# ---------------------------------------------------------------- source videos
def _sources(ctx: Context, found: list) -> list[SourceOut]:
    jobs = service.latest_jobs(ctx, [v.id for v in found])
    for v in found:
        v.progress, v.job = _progress(v.engine_meta), jobs.get(v.id)
        v.live = v.origin == "live" and v.live_id is None
        v.rights = v.engine_meta.get("rights") if v.origin in ("url", "live") else None
    return [SourceOut.model_validate(v) for v in found]


@router.get("/sources")
def list_sources(ctx: See, client_id: uuid.UUID | None = None, project_id: uuid.UUID | None = None,
                 status: Literal["pending", "processing", "ready", "failed", "expired"] | None = None,
                 q: Find = None, cursor: str | None = None, limit: Limit = 50) -> SourcePage:
    rows = service.sources(ctx, limit + 1, after(cursor, datetime), client_id=client_id, project_id=project_id,
                           status=status, find=q)
    return SourcePage(items=_sources(ctx, rows[:limit]), next_cursor=_next(rows, limit))


@router.post("/sources", status_code=201)
def add_source(body: NewSource, ctx: Make) -> SourceOut:
    made = service.add_source(ctx, body.project_id, body.upload_id, body.title, body.options.model_dump(exclude_none=True))
    return _sources(ctx, [made])[0]


@router.get("/links")
def get_links(ctx: See) -> LinksAllowed:
    """Can videos be added with a link here?"""
    return LinksAllowed(allowed=get_settings().video_links)


@router.post("/links", status_code=201)
def add_link(body: NewLink, ctx: Make) -> SourceOut:
    """A video on YouTube, Twitch and many other sites. A worker downloads it."""
    made = service.add_from_link(ctx, body.project_id, body.url, body.title, body.options.model_dump(exclude_none=True))
    return _sources(ctx, [made])[0]


# ---------------------------------------------------------------- live streams
@router.post("/live", status_code=201)
def watch_stream(body: NewStream, ctx: Make) -> SourceOut:
    """A stream on YouTube, Twitch and other sites. Its best moments are saved while it runs."""
    more = {"pick_first": body.pick_first, "live_transcript": body.live_transcript}
    if body.live_transcript:
        more["listen_for"] = body.listen_for
    return _sources(ctx, [live.add(ctx, body.project_id, body.url, body.title, body.options.model_dump(exclude_none=True) | more)])[0]


@router.get("/live/{source_id}")
def get_stream(source_id: uuid.UUID, ctx: See) -> LiveOut:
    row, moments = live.state(ctx, source_id)
    meta = row.engine_meta
    now, options = meta.get("live"), meta.get("options") or {}
    return LiveOut(
        source=_sources(ctx, [row])[0], url=row.origin_name, stopping=bool(meta.get("stop_requested")),
        pick_first=bool(options.get("pick_first")), live_transcript=bool(options.get("live_transcript")),
        silent_s=max(0.0, time.time() - now["seen_at"]) if now else None, state=LiveState.model_validate(now) if now else None,
        moments=[MomentOut(id=m.id, title=m.title, state=m.engine_status, video_url=url,
                           clips=[MomentClip.model_validate(c) for c in clips],
                           **{k: m.engine_meta[k] for k in ("reason", "said", "at_s", "length_s", "start_s", "end_s")})
                 for m, clips, url in moments])


@router.post("/live/{source_id}/mark", status_code=202)
def mark_moment(source_id: uuid.UUID, ctx: Make) -> None:
    """Save what just happened as a moment. It is there a few seconds later."""
    live.mark(ctx, source_id)


@router.post("/moments/{moment_id}/clips", status_code=202)
def clip_moment(moment_id: uuid.UUID, body: Part, ctx: Make) -> None:
    """Make clips of this part of a moment, one for each shape."""
    live.choose(ctx, moment_id, body.start_s, body.end_s)


@router.delete("/moments/{moment_id}", status_code=204)
def drop_moment(moment_id: uuid.UUID, ctx: Make) -> None:
    """Only one that no clip was made of."""
    live.drop(ctx, moment_id)


@router.get("/sources/{source_id}")
def get_source(source_id: uuid.UUID, ctx: See) -> SourceOut:
    return _sources(ctx, [service.source(ctx, source_id)])[0]


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: uuid.UUID, ctx: Make) -> None:
    """Also deletes its clips."""
    service.delete_source(ctx, source_id)


# ---------------------------------------------------------------- clips
def clips_out(ctx: Context, found: list[tuple]) -> list[ClipOut]:
    jobs = service.latest_jobs(ctx, [clip.id for clip, _ in found])
    people = clients.names(ctx, [clip.editor_membership_id for clip, _ in found])
    for clip, v in found:
        clip.assignee = people.get(clip.editor_membership_id)
        clip.version, clip.progress, clip.job = v.version if v else 0, _progress(clip.engine_meta), jobs.get(clip.id)
        clip.note = clip.engine_meta.get("caption_note")
        clip.why, clip.joined = clip.engine_meta.get("why"), len(service.joined_of(clip))
        clip.duration_s = v.duration_s if v else clip.end_s - clip.start_s
        clip.cover_url = storage.cover_link(v.cover_key) if v and v.cover_key else None
    return [ClipOut.model_validate(clip) for clip, _ in found]


@router.get("/clips")
def list_clips(ctx: See, client_id: uuid.UUID | None = None, project_id: uuid.UUID | None = None,
               source_id: uuid.UUID | None = None, q: Find = None, cursor: str | None = None,
               limit: Limit = 50,
               render_status: Literal["queued", "rendering", "ready", "failed"] | None = None,
               review_status: ReviewStatus | None = None, mine: bool = False,
               made_on: date | None = None, unplanned: bool = False) -> ClipPage:
    """`made_on` is a day in the workspace's time zone. `mine`: only those given to this person.
    `unplanned`: only those without a post."""
    rows = service.clip_list(ctx, limit + 1, after(cursor, datetime), client_id=client_id, project_id=project_id,
                             source_id=source_id, render_status=render_status, review_status=review_status, mine=mine,
                             find=q, made_on=made_on, unplanned=unplanned)
    return ClipPage(items=clips_out(ctx, rows[:limit]), next_cursor=_next([r[0] for r in rows], limit))


@router.post("/clips/join", status_code=201)
def join_clips(body: Join, ctx: Edit) -> ClipOut:
    """Makes one longer video of finished clips. It is a new clip, and the others stay as they are."""
    return clips_out(ctx, [service.clip(ctx, service.join(ctx, body.clip_ids, body.title))])[0]


@router.get("/clips/{clip_id}")
def get_clip(clip_id: uuid.UUID, ctx: See) -> ClipOut:
    return clips_out(ctx, [service.clip(ctx, clip_id)])[0]


@router.delete("/clips/{clip_id}", status_code=204)
def delete_clip(clip_id: uuid.UUID, ctx: Edit) -> None:
    service.delete_clip(ctx, clip_id)


@router.put("/clips/{clip_id}/assignee")
def assign_clip(clip_id: uuid.UUID, body: Assignment, ctx: Edit) -> ClipOut:
    values = {"editor_membership_id" if k == "member_id" else k: getattr(body, k) for k in body.model_fields_set}
    service.assign(ctx, clip_id, values)
    return clips_out(ctx, [service.clip(ctx, clip_id)])[0]


@router.get("/clips/{clip_id}/versions")
def list_versions(clip_id: uuid.UUID, ctx: See) -> VersionList:
    out = []
    for v in service.versions(ctx, clip_id):
        fields = {k: getattr(v, k) for k in VersionOut.model_fields if k not in ("copy_", "content_hash", "subtitles")}
        fields["edit_spec"] = {k: v.edit_spec.get(k) for k in SHOWN_SPEC}
        fields["subtitles"] = bool(v.edit_spec.get("cues"))
        out.append(VersionOut(copy=v.copy, content_hash=v.content_hash.hex(), **fields))
    return VersionList(items=out)


@router.post("/clips/{clip_id}/versions")
def edit_clip(clip_id: uuid.UUID, body: NewVersion, ctx: Edit) -> ClipOut:
    service.edit(ctx, clip_id, body.base_version, body.changes())
    return clips_out(ctx, [service.clip(ctx, clip_id)])[0]


@router.get("/clips/{clip_id}/checks")
def get_checks(clip_id: uuid.UUID, ctx: See) -> CheckList:
    version, found = service.check(ctx, clip_id)
    return CheckList(version=version, items=found)


@router.get("/clips/{clip_id}/editing")
def get_editing(clip_id: uuid.UUID, ctx: Edit) -> Editing:
    found = service.editing(ctx, clip_id)
    copy, picture = found["work_copy"], found["cover_picture"]
    if picture:
        picture["url"] = storage.link(picture.pop("key"), "image/jpeg")
    if copy:
        copy["video_url"] = storage.link(copy.pop("video"), "video/mp4")
        copy["strip_url"] = storage.link(copy.pop("strip"), "image/jpeg")
    found["effects"] = Effects(**{k: v for k, v in found["effects"].items() if k in Effects.model_fields})
    return Editing(**found)


@router.post("/clips/{clip_id}/pictures", status_code=201)
def add_picture(clip_id: uuid.UUID, picture: Annotated[bytes, Body(media_type="image/jpeg")], ctx: Edit) -> Picture:
    """An own picture for the cover. A new version with `cover_picture` uses it."""
    new = service.add_picture(ctx, clip_id, picture)
    return Picture(id=new.id, url=storage.link(new.object_key, "image/jpeg"))


@router.post("/clips/{clip_id}/versions/{number}/restore")
def restore_version(clip_id: uuid.UUID, number: int, body: Restore, ctx: Edit) -> ClipOut:
    """Makes a new version with the video, texts and settings of an older one."""
    service.restore(ctx, clip_id, body.base_version, number)
    return clips_out(ctx, [service.clip(ctx, clip_id)])[0]


@router.get("/clips/{clip_id}/subtitles", response_class=Response, responses={200: {"content": {"text/plain": {}}}})
def get_subtitles(clip_id: uuid.UUID, ctx: See, format: Literal["srt", "vtt"] = "srt",
                  version: Annotated[int | None, Query(ge=1)] = None) -> Response:
    """The captions of a finished version as a file, for players and platforms that show them themselves."""
    clip, v = service.version(ctx, clip_id, version)
    cues = v.edit_spec.get("cues")
    if not cues:
        raise ApiError(404, "not_found", "This version has no captions." if cues is not None else
                       "This version is older than subtitle files. Make a new version first.")
    text = subtitles.srt(cues) if format == "srt" else subtitles.vtt(cues)
    return Response(text, media_type="application/x-subrip" if format == "srt" else "text/vtt", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{clip.title or "clip"} v{v.version}.{format}')}"})


@router.get("/clips/{clip_id}/media")
def get_media(clip_id: uuid.UUID, ctx: See, version: Annotated[int | None, Query(ge=1)] = None,
              download: bool = False) -> Media:
    clip, v = service.version(ctx, clip_id, version)
    name = f"{clip.title or 'clip'} v{v.version}.mp4" if download else None
    return Media(video_url=storage.link(v.video_key, "video/mp4", name),
                 cover_url=v.cover_key and storage.cover_link(v.cover_key))
