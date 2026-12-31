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
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from sqlalchemy import delete, func, select, update

from app import live as studio
from app import pipeline
from app.config import get_settings
from app.core import filter_proxy, storage
from app.core.running import hide_memory
from app.core.errors import ApiError
from app.core.tenancy import tenant_session
from app.engine import context
from app.modules import all_models  # noqa: F401  SQLAlchemy needs every table that another one refers to
from app.modules.ai_gateway import service as ai
from app.modules.analytics import learn
from app.modules.billing import service as billing
from app.modules.brands import service as brands
from app.modules.brands.models import Brand
from app.modules.campaigns import service as campaigns
from app.modules.content import service as content
from app.modules.content.models import Clip, ClipPicture, ClipVersion, ContentProject, SourceVideo
from app.modules.drive import service as drive
from app.modules.production import files, jobs
from app.modules.production.live_store import store_for
from app.modules.production.models import Job
from app.modules.production.store import HostedJobStore
from app.modules.social.platforms.base import NeedsReconnect
from app.modules.social.platforms.base import Refused as DriveRefused
from app.modules.texts import service as texts
from app.modules.texts.models import WrittenText
from app.services import cards, llm, moments, rights, video_editor, writing
from app.services import ingest as downloads
from app.utils import progress, runtime_settings
from app.utils.errors import public_error
from app.utils.logs import setup_logging
from app.utils.media import MediaError, probe

log = logging.getLogger(__name__)
FINISHED, LOST = 0, 3  # exit codes; anything else means "try again"
SECRETS = ("DATABASE_URL", "MIGRATION_DATABASE_URL", "CREDENTIAL_KEYS", "STORAGE_ACCESS_KEY", "STORAGE_SECRET_KEY",
           "MAIL_URL", "REDIS_URL", "GOOGLE_CLIENT_SECRET", "META_APP_SECRET", "TIKTOK_CLIENT_SECRET", "RAZORPAY_KEY_SECRET",
           "RAZORPAY_WEBHOOK_SECRET")


class Refused(Exception):
    """The job can't succeed. Trying again would not help."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _fetch_files(brand: Brand, prefs: dict, folder: Path) -> None:
    if brand.logo_key:
        prefs["brand"]["logo"] = folder / "logo.png"
        storage.fetch(brand.logo_key, prefs["brand"]["logo"])
    if brand.font_key and prefs["caption_look"].get("font") == "own":
        prefs["caption_look"] |= {"font_file": folder / "brand.ttf", "font_scale": brand.font_scale}
        storage.fetch(brand.font_key, prefs["caption_look"]["font_file"])


def _preferences(org_id: uuid.UUID, brand: Brand, folder: Path) -> dict:
    """The brand's look and voice, and the workspace's AI provider with its key, in the engine's names."""
    out = brands.preferences(brand)
    _fetch_files(brand, out, folder)
    with tenant_session(org_id) as s:
        return out | ai.preferences(s) | {"keep_words": True}


def _settings(folder: Path):
    settings = get_settings().model_copy(update={
        "data_dir": folder, "db_path": None, "telegram_bot_token": "", "telegram_owner_chat_id": 0,
        "instagram_access_token": "", "instagram_user_id": "", "youtube_client_secrets": None, "most_replayed": False})
    settings.ensure_dirs()
    return settings


def _look(brand: Brand, folder: Path) -> context.EngineContext:
    """For drawing only: no job to report to, and no AI."""
    prefs = brands.preferences(brand)
    _fetch_files(brand, prefs, folder)
    return context.EngineContext(_settings(folder), None, prefs, None)


def _context(lease: jobs.Lease, row: SourceVideo | Clip, brand: Brand, folder: Path, next_steps: list
             ) -> context.EngineContext:
    if learned := learn.for_engine(row.org_id, row.client_id):
        (folder / "learned.json").write_text(json.dumps(learned))
    return context.EngineContext(_settings(folder), HostedJobStore(row.org_id, row.client_id, row.project_id, lease),
                                 _preferences(row.org_id, brand, folder), lambda task, job_id: next_steps.append((task, job_id)),
                                 ai.Ledger(row.org_id, row.client_id, lease.job_id))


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
def _bring(ctx: context.EngineContext, source: SourceVideo) -> Callable[[str, Path], None] | None:
    """How to copy it from the Google Drive of whoever picked it, if it is not in our storage yet."""
    if source.drive_file_id is None or storage.size(source.object_key) == source.bytes:
        return None

    def copy(key: str, path: Path) -> None:
        job_id = source.id.hex
        with context.use(ctx):
            ctx.jobs.update(job_id, status="downloading")
            progress.start(job_id, progress.SOURCE_STAGES)
            tell = progress.Stepper(job_id)
            tell("download", detail="Copying from Google Drive")
            try:
                drive.copy(source.org_id, source.created_by, source.drive_file_id, source.bytes, path,
                           lambda done: tell("download", pct=100 * done / source.bytes))
            except NeedsReconnect:
                why = "Google Drive has to be connected again by the person who picked this video. After that, try again."
                progress.fail_active(job_id, why)
                raise Refused("drive_sign_in", why) from None
            except DriveRefused as e:
                progress.fail_active(job_id, str(e))
                raise Refused("drive_refused", str(e)) from None
            storage.put(key, path, "video/mp4")
    return copy


def _download(lease: jobs.Lease, ctx: context.EngineContext, source: SourceVideo) -> Path:
    """The video behind a link. Afterwards it is in our storage like an uploaded one."""
    limits, job_id = get_settings(), source.id.hex
    if not limits.video_links:
        raise Refused("not_configured", "Videos from links are not switched on for this server.")

    def check(info: dict) -> None:
        length = info.get("duration") or 0
        if length > limits.hosted_max_video_hours * 3600:
            raise Refused("bad_length", f"Videos can be up to {limits.hosted_max_video_hours} hours long.")
        with tenant_session(lease.org_id) as s:
            billing.need(s, "processing_minutes", max(length / 60, 0.01))
    with filter_proxy.running() as proxy, context.use(replace(ctx, settings=ctx.settings.model_copy(
            update={"fetch_proxy": proxy}))):
        ctx.jobs.update(job_id, status="downloading")
        progress.start(job_id, progress.SOURCE_STAGES)
        tell = progress.Stepper(job_id)
        tell("download", detail="Connecting to the site…")
        try:
            path, meta = downloads.download_url(source.origin_name, ctx.settings.raw_dir, on_progress=tell, check=check)
        except ConnectionError:
            raise  # worth another try
        except (Refused, ApiError) as e:
            progress.fail_active(job_id, e.message)
            raise Refused(e.code, e.message) from None
        except Exception as e:
            why = public_error(e).message
            if isinstance(e, ValueError) and "live stream" in str(e):
                why = "This is live right now. Add it again when the stream is over."
            log.warning("could not download the link of %s: %s", source.id, e)
            progress.fail_active(job_id, why)
            raise Refused("source_unavailable", why) from None
    size = path.stat().st_size
    if size > limits.hosted_max_upload_gb * 1024 ** 3:
        raise Refused("too_large", f"Files can be up to {limits.hosted_max_upload_gb} GB.")
    storage.put(source.object_key, path, "video/mp4")
    options = pipeline.job_options({"meta": source.engine_meta})
    duration, clip_s = float(meta.get("duration") or 0), float(options["clip_seconds"])
    heatmap = meta.pop("heatmap", None)
    long_enough = duration >= max(180.0, clip_s * 4)
    peaks = moments.heatmap_peaks(heatmap, duration, clip_s, int(options["clips"])) if long_enough else []
    risk = rights.assess(meta.pop("rights_info", None), "url")
    title = source.title if source.engine_meta.get("named") else (meta.get("title") or source.title)[:100]
    try:
        with tenant_session(lease.org_id) as s:
            lease.check(s)
            billing.need(s, "storage_gb", size / billing.GB)
            s.execute(update(SourceVideo).where(SourceVideo.id == source.id).values(bytes=size))
    except ApiError as e:
        storage.delete(source.object_key)
        raise Refused(e.code, e.message) from None
    ctx.jobs.update(job_id, title=title, meta={"source": meta, "rights": risk, "fetched": True, "most_replayed": peaks})
    source.bytes = size
    return path


def ingest(lease: jobs.Lease, source_id: uuid.UUID, folder: Path) -> None:
    source, _, brand = _load(lease, SourceVideo, source_id)
    next_steps: list[tuple[str, str]] = []
    ctx = _context(lease, source, brand, folder, next_steps)
    if source.origin == "url" and (source.bytes is None or storage.size(source.object_key) != source.bytes):
        fetched = _download(lease, ctx, source)
        raw = files.source(source.object_key, source.bytes, folder, lambda key, part: fetched.replace(part))
    else:
        raw = files.source(source.object_key, source.bytes, folder, _bring(ctx, source))
    limit = get_settings().hosted_max_video_hours
    try:
        files.check_video(raw)
        info = probe(raw)
    except MediaError as e:
        err = public_error(e)
        raise Refused(err.code, err.message) from None
    if not 1 <= info.duration <= limit * 3600:
        raise Refused("bad_length", f"Videos can be between 1 second and {limit} hours long.")
    try:
        with tenant_session(lease.org_id) as s:
            lease.check(s)
            # An earlier attempt may have stopped half-way through making clips. None of them was rendered yet, because
            # rendering is queued only at the end of this job.
            s.execute(delete(Clip).where(Clip.source_id == source_id))
            s.execute(update(SourceVideo).where(SourceVideo.id == source_id).values(
                duration_s=info.duration, width=info.width, height=info.height, error=None))
            billing.need(s, "processing_minutes", 0)
    except ApiError as e:  # the plan's limit: nothing above was saved, so this video doesn't count
        raise Refused(e.code, f"This video is {info.duration / 60:.0f} minutes long, which is more than is left. {e.message}") from None
    ctx.jobs.update(source_id.hex, status="queued", raw_path=str(raw))
    with context.use(ctx):
        pipeline.ingest_source(source_id.hex)
    _stop_if_failed(ctx.jobs, source_id)
    with tenant_session(lease.org_id) as s:
        for task, clip_id in next_steps:
            if task != "render_clip_task":
                raise Refused("unsupported", "This kind of video is not supported here.")
            jobs.enqueue(s, "render", source.client_id, uuid.UUID(clip_id))
        billing.count(s, "processing_seconds", info.duration, f"source:{source_id}", source.client_id)
        jobs.succeed(s, lease)


# ---------------------------------------------------------------- watch a live stream
def live(lease: jobs.Lease, stream_id: uuid.UUID, folder: Path) -> None:
    """For hours. A restart of the server, or the next attempt, goes on where this one stopped."""
    if not get_settings().video_links:
        raise Refused("not_configured", "Live streams are not switched on for this server.")
    row, _, brand = _load(lease, SourceVideo, stream_id)
    try:
        with tenant_session(lease.org_id) as s:
            billing.need(s, "processing_minutes", 0.01)
    except ApiError as e:
        raise Refused(e.code, e.message) from None

    recording: list[str] = []  # the stream was over already: what it left is a video like any other

    def dispatch(task: str, job_id: str) -> None:
        if task == "ingest_source_task":
            return recording.append(job_id)
        with tenant_session(lease.org_id) as s:
            lease.check(s)
            jobs.enqueue(s, "render", row.client_id, uuid.UUID(job_id))
    store = store_for(row, lease.org_id, lease)
    ctx = _context(lease, row, brand, folder, [])
    with filter_proxy.running() as proxy, context.use(replace(
            ctx, jobs=store, dispatch=dispatch, settings=ctx.settings.model_copy(update={"fetch_proxy": proxy}))):
        studio.watch(stream_id.hex)
    meta = store.get(stream_id.hex)["meta"]
    watched, counted = (meta.get("live") or {}).get("watched_s") or 0, meta.get("counted_s") or 0
    with tenant_session(lease.org_id) as s:
        lease.check(s)
        if watched > counted:
            billing.count(s, "processing_seconds", watched - counted, f"live:{lease.token}", row.client_id)
    store.update(stream_id.hex, meta={"counted_s": watched})
    _stop_if_failed(store, stream_id)
    with tenant_session(lease.org_id) as s:
        jobs.succeed(s, lease, tell=not recording)
        if recording:
            s.execute(update(SourceVideo).where(SourceVideo.id == stream_id).values(
                object_key=storage.new_key(lease.org_id, row.client_id, "source", ".mp4")))
            jobs.enqueue(s, "ingest", row.client_id, stream_id)


# ---------------------------------------------------------------- render a clip
AROUND_S, ENOUGH_S = 30, 10  # of the original before and after a clip, for the editor


def _work_copy(clip: Clip, source: SourceVideo, raw: Path, folder: Path) -> dict | None:
    """Files for the clip editor, unless there are some that reach far enough. The clip is fine without them."""
    length = source.duration_s or clip.end_s
    if (clip.work_key and clip.work_start_s <= max(0.0, clip.start_s - ENOUGH_S)
            and min(length, clip.end_s + ENOUGH_S) <= clip.work_end_s + 0.1):
        return None
    start, end = max(0.0, clip.start_s - AROUND_S), min(length, clip.end_s + AROUND_S)
    try:
        video_editor.make_work_copy(raw, folder / "work.mp4", folder / "strip.jpg", start, end)
        return {"work_start_s": start, "work_end_s": end}
    except MediaError as e:
        log.warning("no work copy for clip %s: %s", clip.id, e)
        return None


def render(lease: jobs.Lease, clip_id: uuid.UUID, folder: Path) -> None:
    began = time.monotonic()
    clip, source, brand = _load(lease, Clip, clip_id)
    if content.joined_of(clip):
        return join(lease, clip, folder)
    ctx = _context(lease, clip, brand, folder, [])
    raw = files.source(source.object_key, source.bytes, folder)
    ctx.jobs.update(clip_id.hex, status="queued", raw_path=str(raw), output_path=None,
                    meta={"cover_path": None, "cover_image": _own_cover(lease, clip, folder)})
    with context.use(ctx):
        out = pipeline.render_clip(clip_id.hex)
        _stop_if_failed(ctx.jobs, clip_id)
        row = ctx.jobs.get(clip_id.hex)
        copy = pipeline.post_package(row["title"] or "", row["meta"], _required(lease, clip))
    if out is None:
        raise RuntimeError("the engine did not start the render")
    cover = Path(row["meta"]["cover_path"]) if row["meta"].get("cover_path") else None
    _finish(lease, clip, began, folder, out, cover, row["meta"], copy, brand.kit_version, _work_copy(clip, source, raw, folder))


def _required(lease: jobs.Lease, clip: Clip) -> str:
    with tenant_session(lease.org_id) as s:
        return campaigns.required_words(s, clip.project_id)


def _own_cover(lease: jobs.Lease, clip: Clip, folder: Path) -> str | None:
    if not (picture_id := clip.engine_meta.get("cover_picture")):
        return None
    with tenant_session(lease.org_id) as s:
        picture = s.get(ClipPicture, uuid.UUID(picture_id))
        if picture is None or picture.clip_id != clip.id:
            return None
    storage.fetch(picture.object_key, folder / "own_cover.jpg")
    return str(folder / "own_cover.jpg")


def _finish(lease: jobs.Lease, clip: Clip, began: float, folder: Path, out: Path, cover: Path | None, meta: dict, copy: dict,
            kit_version: int | None, work: dict | None = None) -> None:
    """Puts the finished files into storage, and makes them the next version of the clip."""
    clip_id, info = clip.id, probe(out)
    with out.open("rb") as f:
        sha256 = hashlib.file_digest(f, "sha256").digest()

    with tenant_session(lease.org_id) as s:
        attempt = lease.take(s).attempt

    def key(n: int, name: str) -> str:
        return storage.result_key(lease.org_id, clip.client_id, lease.job_id, n, name)
    storage.put(key(attempt, "clip.mp4"), out, "video/mp4")
    if cover:
        storage.put(key(attempt, "cover.jpg"), cover, "image/jpeg")
    if work:
        work |= {"work_key": key(attempt, "work.mp4"), "strip_key": key(attempt, "strip.jpg")}
        storage.put(work["work_key"], folder / "work.mp4", "video/mp4")
        storage.put(work["strip_key"], folder / "strip.jpg", "image/jpeg")
    with tenant_session(lease.org_id) as s:
        jobs.succeed(s, lease)
        billing.count(s, "render_seconds", time.monotonic() - began, f"render:{lease.token}", clip.client_id)
        content.save_render(
            s, clip_id, meta, copy=copy, brand_kit_version=kit_version, video_sha256=sha256,
            video_key=key(attempt, "clip.mp4"), cover_key=key(attempt, "cover.jpg") if cover else None,
            bytes=out.stat().st_size, duration_s=info.duration, width=info.width, height=info.height)
        if work:
            s.execute(update(Clip).where(Clip.id == clip_id).values(work))
    for n in range(1, attempt):  # files of attempts that stopped between uploading and finishing
        for name in ("clip.mp4", "cover.jpg", "work.mp4", "strip.jpg"):
            storage.delete(key(n, name))


JOIN_STAGES = [("render", "Join the clips into one video"), ("finish", "Save the video")]


def join(lease: jobs.Lease, clip: Clip, folder: Path) -> None:
    """One video out of finished ones. Their texts and captions come along, moved to where they are now."""
    began = time.monotonic()
    ids = [uuid.UUID(p["version"]) for p in content.joined_of(clip)]
    with tenant_session(lease.org_id) as s:
        found = {v.id: v for v in s.scalars(select(ClipVersion).where(ClipVersion.id.in_(ids)))}
    if len(found) < len(ids):
        raise Refused("not_found", "One of these clips was deleted in the meantime.")
    parts, ctx = [found[i] for i in ids], _context(lease, clip, _load(lease, Clip, clip.id)[2], folder, [])
    ctx.jobs.update(clip.id.hex, status="rendering")
    with context.use(ctx):
        progress.start(clip.id.hex, JOIN_STAGES)
        tell = progress.Stepper(clip.id.hex)
        tell("render", detail=f"Joining {len(parts)} clips", pct=0)
        paths = []
        for n, part in enumerate(parts):
            paths.append(folder / f"part{n}.mp4")
            storage.fetch(part.video_key, paths[-1])
        out = video_editor.concat_clips(paths, folder / "joined.mp4", *video_editor.format_size(clip.format),
                                        on_progress=lambda p: tell("render", pct=p))
        tell("render", "done")
        tell("finish", "done")
        cues, words, at = [], [], 0.0
        for part, path in zip(parts, paths, strict=True):
            spec, length = part.edit_spec, probe(path).duration
            cues += [[c[0] + at, c[1] + at, *c[2:]] for c in spec.get("cues") or []]
            words += [[w[0] - spec["start_s"] + at, w[1] - spec["start_s"] + at, *w[2:]]
                      for w in (spec.get("words") or {}).get("items") or [] if spec["start_s"] <= w[0] < spec["end_s"]]
            at += length
        ctx.jobs.update(clip.id.hex, status="awaiting_approval", start_s=0.0, end_s=at, error=None,
                        meta={"cues": cues, "hook_text": parts[0].edit_spec.get("hook_text"), "words": {"from": 0.0, "to": at, "items": words}})
        row = ctx.jobs.get(clip.id.hex)
        copy = pipeline.post_package(row["title"] or "", row["meta"], _required(lease, clip))
    cover = folder / "cover.jpg" if parts[0].cover_key else None
    if cover:
        storage.fetch(parts[0].cover_key, cover)
    _finish(lease, clip, began, folder, out, cover, row["meta"], copy, None)  # the parts may have had different looks


# ---------------------------------------------------------------- a picture of a brand kit
def preview(lease: jobs.Lease, brand_id: uuid.UUID, folder: Path) -> None:
    with tenant_session(lease.org_id) as s:
        brand = s.get(Brand, brand_id)
        if brand is None:
            raise Refused("not_found", "This was deleted in the meantime.")
        if brand.preview_version == brand.kit_version:
            jobs.succeed(s, lease)
            return
    ctx = _look(brand, folder)
    with context.use(ctx):
        out = pipeline.brand_preview(folder / "preview.jpg", (brand.kit.get("formats") or ["vertical"])[0],
                                     brand.kit.get("caption_style"))
    key = storage.new_key(lease.org_id, brand.client_id, "preview", ".jpg")
    storage.put(key, out, "image/jpeg")
    with tenant_session(lease.org_id) as s:
        jobs.succeed(s, lease)
        s.execute(update(Brand).where(Brand.id == brand_id).values(preview_key=key, preview_version=brand.kit_version))


# ---------------------------------------------------------------- a text from a clip
def _said(clip: Clip) -> str:
    heard = clip.engine_meta.get("words") or {}
    return " ".join(w[2] for w in heard.get("items") or [] if clip.start_s <= w[0] < clip.end_s)


def write(lease: jobs.Lease, text_id: uuid.UUID, folder: Path) -> None:
    with tenant_session(lease.org_id) as s:
        row = s.get(WrittenText, text_id)
        if row is None:
            raise Refused("not_found", "This was deleted in the meantime.")
    clip, source, brand = _load(lease, Clip, row.clip_id)
    found = {"title": row.title, "body": row.body, "data": row.data}
    if row.by_ai:
        said = _said(clip)
        if len(said.split()) < texts.ENOUGH_WORDS:
            raise Refused("no_speech", "Hardly anything is said in this clip, so there is nothing to write about.")
        ctx = _context(lease, clip, brand, folder, [])
        with context.use(ctx):
            if not llm.enabled(ctx.preferences):
                raise Refused("no_ai", texts.NO_AI)
            try:
                found = writing.write(row.kind, said, source.title or "", clip.title or "", {**runtime_settings.load()},
                                      avoid=[row.body] if row.body else None)
            except llm.LLMError as e:
                raise Refused("ai_failed", public_error(e).message) from None
        if row.kind == "quote_card":
            found["title"] = row.title  # who said it
    key = None
    if row.kind == "quote_card":
        with context.use(_look(brand, folder)):
            out = cards.quote_card(folder / "card.jpg", found["body"], found["title"])
        key = storage.new_key(lease.org_id, clip.client_id, "card", ".jpg")
        storage.put(key, out, "image/jpeg")
    with tenant_session(lease.org_id) as s:
        jobs.succeed(s, lease)
        s.execute(update(WrittenText).where(WrittenText.id == text_id).values(
            **found, status="ready", error=None, picture_key=key, by_ai=False,
            updated_at=func.now()))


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
        {"ingest": ingest, "render": render, "preview": preview, "write": write, "live": live}[job.kind](lease, job.subject_id, folder)
        return FINISHED
    except Refused as e:
        jobs.fail(lease, e.code, e.message)
        return FINISHED
    except jobs.LeaseLost:
        log.warning("job %s was given to another worker", job_id)
        return LOST


if __name__ == "__main__":
    hide_memory()
    _die_with_the_worker()
    sys.exit(main(*sys.argv[1:]))
