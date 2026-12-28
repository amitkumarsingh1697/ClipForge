"""One attempt at one job, in its own process:  python -m app.modules.production.run <workspace> <job> <token>

The worker starts this process, watches it, and kills it together with every ffmpeg it started. The engine reads files
from strangers, so a crash here must not take the worker down.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import signal
import sys
import threading
import time
import uuid
from pathlib import Path

from sqlalchemy import delete, func, select, update

from app import pipeline
from app.config import get_settings
from app.core import storage
from app.core.tenancy import tenant_session
from app.engine import context
from app.modules import all_models  # noqa: F401  SQLAlchemy needs every table that another one refers to
from app.modules.brands.models import Brand
from app.modules.content.models import Clip, ClipVersion, ContentProject, SourceVideo
from app.modules.production import files, jobs
from app.modules.production.models import Job
from app.modules.production.store import HostedJobStore
from app.utils.errors import public_error
from app.utils.logs import setup_logging
from app.utils.media import MediaError, probe

log = logging.getLogger(__name__)
FINISHED, LOST = 0, 3  # exit codes; anything else means "try again"
SECRETS = ("DATABASE_URL", "MIGRATION_DATABASE_URL", "CREDENTIAL_KEYS", "STORAGE_ACCESS_KEY", "STORAGE_SECRET_KEY",
           "MAIL_URL", "REDIS_URL")


class Refused(Exception):
    """The job can't succeed. Trying again would not help."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _preferences(brand: Brand) -> dict:
    """The brand's choices, in the engine's names. The AI key joins in F-10, with the workspace's choice of model."""
    kit = brand.kit or {}
    return {k: kit[k] for k in ("watermark", "beat_volume", "default_hashtags") if kit.get(k) is not None}


def _context(lease: jobs.Lease, row: SourceVideo | Clip, brand: Brand, folder: Path, next_steps: list
             ) -> context.EngineContext:
    settings = get_settings().model_copy(update={
        "data_dir": folder, "db_path": None, "telegram_bot_token": "", "telegram_owner_chat_id": 0,
        "instagram_access_token": "", "instagram_user_id": "", "youtube_client_secrets": None, "most_replayed": False})
    settings.ensure_dirs()
    return context.EngineContext(settings, HostedJobStore(row.org_id, row.client_id, row.project_id, lease),
                                 _preferences(brand), lambda task, job_id: next_steps.append((task, job_id)))


def _stop_if_failed(store: HostedJobStore, row_id: uuid.UUID) -> None:
    row = store.get(row_id.hex)
    if row["status"] == "failed":  # the engine has already explained why
        raise Refused(row["meta"].get("error_code") or "failed", row["error"] or "Processing failed.")


def _load(lease: jobs.Lease, model: type, row_id: uuid.UUID) -> tuple:
    with tenant_session(lease.org_id) as s:
        row = s.get(model, row_id)
        if row is None:
            raise Refused("not_found", "This was deleted in the meantime.")
        source = row if model is SourceVideo else s.get(SourceVideo, row.source_id)
        brand = s.scalar(select(Brand).join(ContentProject, ContentProject.brand_id == Brand.id)
                         .where(ContentProject.id == row.project_id))
        return row, source, brand


# ---------------------------------------------------------------- find the moments
def ingest(lease: jobs.Lease, source_id: uuid.UUID, folder: Path) -> None:
    source, _, brand = _load(lease, SourceVideo, source_id)
    next_steps: list[tuple[str, str]] = []
    ctx = _context(lease, source, brand, folder, next_steps)
    raw = files.source(source.object_key, source.bytes, folder)
    limit = get_settings().hosted_max_video_hours
    try:
        files.check_video(raw)
        info = probe(raw)
    except MediaError as e:
        err = public_error(e)
        raise Refused(err.code, err.message) from None
    if not 1 <= info.duration <= limit * 3600:
        raise Refused("bad_length", f"Videos can be between 1 second and {limit} hours long.")
    with tenant_session(lease.org_id) as s:
        lease.check(s)
        # An earlier attempt may have stopped half-way through making clips. None of them was rendered yet, because
        # rendering is queued only at the end of this job.
        s.execute(delete(Clip).where(Clip.source_id == source_id))
        s.execute(update(SourceVideo).where(SourceVideo.id == source_id).values(
            duration_s=info.duration, width=info.width, height=info.height, error=None))
    ctx.jobs.update(source_id.hex, status="queued", raw_path=str(raw))
    with context.use(ctx):
        pipeline.ingest_source(source_id.hex)
    _stop_if_failed(ctx.jobs, source_id)
    with tenant_session(lease.org_id) as s:
        for task, clip_id in next_steps:
            if task != "render_clip_task":
                raise Refused("unsupported", "This kind of video is not supported here.")
            jobs.enqueue(s, "render", source.client_id, uuid.UUID(clip_id))
        jobs.succeed(s, lease)


# ---------------------------------------------------------------- render a clip
def _content_hash(video: Path, *parts: dict) -> bytes:
    h = hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode())
    with video.open("rb") as f:
        h.update(hashlib.file_digest(f, "sha256").digest())
    return h.digest()


EDIT_FIELDS = ("format", "captions", "caption_style", "hook", "hook_text", "progress_bar", "jump_cuts", "zoom",
               "cover_intro", "tease", "replay", "beat", "beat_track", "cover_text")


def render(lease: jobs.Lease, clip_id: uuid.UUID, folder: Path) -> None:
    clip, source, brand = _load(lease, Clip, clip_id)
    ctx = _context(lease, clip, brand, folder, [])
    raw = files.source(source.object_key, source.bytes, folder)
    ctx.jobs.update(clip_id.hex, status="queued", raw_path=str(raw), output_path=None, meta={"cover_path": None})
    with context.use(ctx):
        out = pipeline.render_clip(clip_id.hex)
        _stop_if_failed(ctx.jobs, clip_id)
        row = ctx.jobs.get(clip_id.hex)
        copy = pipeline.post_package(row["title"] or "", row["meta"])
    if out is None:
        raise RuntimeError("the engine did not start the render")
    cover = Path(row["meta"]["cover_path"]) if row["meta"].get("cover_path") else None
    spec = {k: row["meta"].get(k) for k in EDIT_FIELDS} | {"start_s": clip.start_s, "end_s": clip.end_s}
    info = probe(out)

    with tenant_session(lease.org_id) as s:
        attempt = lease.take(s).attempt

    def key(n: int, name: str) -> str:
        return storage.result_key(lease.org_id, clip.client_id, lease.job_id, n, name)
    storage.put(key(attempt, "clip.mp4"), out, "video/mp4")
    if cover:
        storage.put(key(attempt, "cover.jpg"), cover, "image/jpeg")
    with tenant_session(lease.org_id) as s:
        jobs.succeed(s, lease)
        number = 1 + (s.scalar(select(func.max(ClipVersion.version)).where(ClipVersion.clip_id == clip_id)) or 0)
        version = ClipVersion(
            id=uuid.uuid4(), clip_id=clip_id, version=number, edit_spec=spec, copy=copy,
            brand_kit_version=brand.kit_version, content_hash=_content_hash(out, spec, copy),
            video_key=key(attempt, "clip.mp4"), cover_key=key(attempt, "cover.jpg") if cover else None,
            bytes=out.stat().st_size, duration_s=info.duration, width=info.width, height=info.height)
        s.add(version)
        s.flush()
        s.execute(update(Clip).where(Clip.id == clip_id).values(current_version_id=version.id))
    for n in range(1, attempt):  # files of attempts that stopped between uploading and finishing
        for name in ("clip.mp4", "cover.jpg"):
            storage.delete(key(n, name))


# ---------------------------------------------------------------- the process
def _die_with_the_worker() -> None:
    """If the worker is killed, stop too, with everything started from here."""
    parent = os.getppid()

    def watch():
        while os.getppid() == parent:
            time.sleep(1)
        os.killpg(os.getpgrp(), signal.SIGKILL)
    threading.Thread(target=watch, daemon=True).start()


def main(org_id: str, job_id: str, token: str) -> int:
    lease = jobs.Lease(uuid.UUID(org_id), uuid.UUID(job_id), uuid.UUID(token))
    context.require_context()
    setup_logging(get_settings().log_format)
    for name in SECRETS:  # get_settings() has read them; ffmpeg and the others have no use for them
        os.environ.pop(name, None)
    folder = files.scratch(lease.token)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with tenant_session(lease.org_id) as s:
            lease.check(s)
            job = s.get(Job, lease.job_id)
        {"ingest": ingest, "render": render}[job.kind](lease, job.subject_id, folder)
        return FINISHED
    except Refused as e:
        jobs.fail(lease, e.code, e.message)
        return FINISHED
    except jobs.LeaseLost:
        log.warning("job %s was given to another worker", job_id)
        return LOST


if __name__ == "__main__":
    _die_with_the_worker()
    sys.exit(main(*sys.argv[1:]))
