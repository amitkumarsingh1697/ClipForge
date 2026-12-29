"""FastAPI application and webhook endpoints.

FIXES vs the spec:
  * Every ingest endpoint requires X-API-Token (the spec exposed an open
    upload on a public static IP: anyone could fill the disk or run jobs).
    Prefer a private network like Tailscale (free) between phone and server.
  * Uploads are streamed to disk in chunks with a size cap and a type check
    instead of being read into memory.
  * Added URL and live-stream ingestion, job status, and approve/reject
    endpoints (usable without Telegram).
"""
from __future__ import annotations

import html
import hmac
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, HttpUrl
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import live, pipeline
from app.utils.errors import HTTP_CODES, report, stored_error
from app.utils.logs import setup_logging
from app.utils.request_context import RequestContext, error_body
from app.utils.web_security import WebSecurity
from app.config import get_settings
from app.services import ingest, telegram_bot
from app.utils.job_store import get_store
from app.utils.private_files import write_private

setup_logging(get_settings().log_format)
# No public /docs or /openapi.json: they would describe every endpoint to anyone who can reach the port.
app = FastAPI(title="ClipForge", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(RequestContext)
app.add_middleware(WebSecurity)  # added last, so it runs first
ALLOWED_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
UI_FILE = Path(__file__).parent / "static" / "index.html"


@app.exception_handler(StarletteHTTPException)
async def http_error(_request: Request, e: StarletteHTTPException) -> JSONResponse:
    code = HTTP_CODES.get(e.status_code, "error")
    return JSONResponse(error_body(code, e.detail), status_code=e.status_code, headers=e.headers)


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, e: RequestValidationError) -> JSONResponse:
    # What was sent is left out: it can be a password or a key.
    problems = [{"type": p["type"], "loc": p["loc"], "msg": p["msg"]} for p in e.errors()]
    fields = {".".join(str(x) for x in p["loc"][1:]): p["msg"] for p in problems}
    return JSONResponse(error_body("invalid", jsonable_encoder(problems), fields=fields), status_code=422)


LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def require_token(request: Request, x_api_token: str = Header(default=""),
                  token: str = Query(default="")) -> None:
    """X-API-Token header (or ?token= for <video> tags). With no API_TOKEN set,
    only requests from this machine are allowed (local Mac use)."""
    expected = get_settings().api_token
    given = x_api_token or token
    if not expected:
        if request.client and request.client.host in LOCAL_HOSTS:
            return
        raise HTTPException(503, "API_TOKEN is not configured on the server")
    if not hmac.compare_digest(given, expected):
        raise HTTPException(401, "bad or missing X-API-Token")


class UrlIn(BaseModel):
    url: HttpUrl
    title: str | None = None
    formats: list[str] | str | None = None   # vertical, portrait, square, landscape
    clips: int | None = None
    clip_seconds: float | None = None
    captions: bool | None = None
    caption_style: str | None = None
    hook: bool | None = None
    progress_bar: bool | None = None
    jump_cuts: bool | None = None
    zoom: bool | None = None
    cover_intro: bool | None = None
    campaign: str | None = None
    tease: bool | None = None
    replay: bool | None = None
    beat: bool | None = None
    ranking: str | None = None  # what makes a moment good: see app.services.scoring.STRATEGIES
    spoken_language: str | None = None  # "en", "hi", ...: see app.services.subtitles.LANGUAGES
    captions_language: str | None = None
    # for live streams
    pick_first: bool | None = None  # moments wait for a person instead of becoming clips at once
    live_transcript: bool | None = None  # write down what is said, on this computer
    listen_for: list[str] | str | None = None  # words that mark a moment; needs the transcript

    def options(self) -> dict:
        try:
            return pipeline.clean_options(self.formats, self.clips, self.clip_seconds, self.captions,
                                          self.caption_style, self.hook, self.progress_bar, self.jump_cuts,
                                          self.zoom, self.cover_intro, self.campaign, self.tease, self.replay,
                                          self.beat, self.ranking, self.spoken_language, self.captions_language,
                                          self.pick_first, self.live_transcript, self.listen_for)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def ui():
    return UI_FILE.read_text(encoding="utf-8")


@app.get("/api/config", dependencies=[Depends(require_token)])
def api_config():
    from app.services.social_publisher import publishers_configured
    from app.services.video_editor import FORMATS

    s = get_settings()
    return {"formats": {k: f"{w}x{h}" for k, (w, h) in FORMATS.items()},
            "default_formats": [f.strip() for f in s.output_formats.split(",") if f.strip()],
            "clips": s.clips_per_source, "clip_seconds": s.clip_target_s,
            "clip_min_s": s.clip_min_s, "clip_max_s": s.clip_max_s, "captions": s.captions_enabled,
            "caption_style": s.caption_style, "hook": s.hook_overlay, "progress_bar": s.progress_bar,
            "jump_cuts": s.jump_cuts, "zoom": s.zoom_punch, "cover_intro": s.cover_intro,
            "tease": s.payoff_tease, "replay": s.payoff_replay, "beat": s.beat,
            "youtube_privacy": s.youtube_privacy, "music_tracks": _music_tracks(),
            "telegram": bool(s.telegram_bot_token and s.telegram_owner_chat_id),
            **publishers_configured()}


def _music_tracks() -> list[str]:
    from app.services import music

    try:
        return [p.name for p in music.user_tracks(get_settings().data_dir)]
    except OSError:
        return []


class CaptionLookIn(BaseModel):
    """Left out: as before this could be chosen."""
    font: str | None = None  # app.services.transcriber.FONTS
    position: str | None = None
    size: str | None = None
    capitals: bool | None = None
    words: int | None = Field(None, ge=1, le=6)


class SettingsIn(BaseModel):
    llm_provider: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    llm_titles: bool | None = None
    llm_rank: bool | None = None
    whisper_model: str | None = None
    watermark: str | None = None
    beat_volume: float | None = None
    caption_look: CaptionLookIn | None = None
    default_hashtags: str | None = None


@app.get("/api/settings", dependencies=[Depends(require_token)])
def get_runtime_settings():
    from app.utils import runtime_settings

    return runtime_settings.public(runtime_settings.load())


@app.put("/api/settings", dependencies=[Depends(require_token)])
def put_runtime_settings(body: SettingsIn):
    from app.utils import runtime_settings

    changes = body.model_dump(exclude_none=True)
    try:
        return runtime_settings.public(runtime_settings.save(changes))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/api/llm/models", dependencies=[Depends(require_token)])
def llm_models(provider: str, base_url: str):
    from app.services import llm
    from app.utils import runtime_settings

    try:
        return {"models": llm.list_models(provider, base_url, runtime_settings.api_key(runtime_settings.load(), provider, base_url))}
    except llm.LLMError as e:
        raise HTTPException(502, str(e)) from e


@app.post("/api/llm/test", dependencies=[Depends(require_token)])
def llm_test():
    from app.services import llm

    try:
        md = llm.clip_metadata("no way, did you see that jump? that was insane", "Test video", "vertical")
        return {"ok": True, "sample": md}
    except llm.LLMError as e:
        raise HTTPException(502, str(e)) from e


def _with_clips(job: dict) -> dict:
    clips = [{**c, "error": stored_error(c["error"])} for c in get_store().children(job["id"])]
    meta = {k: v for k, v in job["meta"].items() if k != "live"}  # the Live Studio asks for that by itself
    waiting = sum(m["status"] == "waiting" for m in get_store().moments(job["id"])) if job["source_type"] == "live" else 0
    return {**job, "meta": meta, "error": stored_error(job["error"]), "clips": clips, "moments_waiting": waiting}


@app.get("/api/jobs", dependencies=[Depends(require_token)])
def api_jobs(limit: int = Query(30, ge=1, le=200)):
    store = get_store()
    return [_with_clips(j) for j in store.list_sources(limit)]


@app.get("/media/{job_id}.jpg", dependencies=[Depends(require_token)])
def cover(job_id: str):
    job = get_store().get(job_id)
    path = (job or {}).get("meta", {}).get("cover_path")
    if not path or not Path(path).exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg",
                        filename=f"{ingest.safe_name(job['title'] or job_id)}_cover.jpg")


@app.get("/media/{job_id}.srt", dependencies=[Depends(require_token)])
def subtitle_file(job_id: str):
    from app.services import subtitles

    job = get_store().get(job_id)
    if not job or not job["meta"].get("cues"):
        raise HTTPException(404)
    return Response(subtitles.srt(job["meta"]["cues"]), media_type="application/x-subrip", headers={
        "Content-Disposition": f'attachment; filename="{job_id}.srt"'})


@app.get("/media/{job_id}.mp4", dependencies=[Depends(require_token)])
def media(job_id: str):
    job = get_store().get(job_id)
    if not job or not job.get("output_path") or not Path(job["output_path"]).exists():
        raise HTTPException(404)
    return FileResponse(job["output_path"], media_type="video/mp4",
                        filename=f"{ingest.safe_name(job['title'] or job_id)}_{job['meta'].get('format', '')}.mp4")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/upload", dependencies=[Depends(require_token)])
async def upload(file: UploadFile = File(...), formats: str | None = Form(None), clips: int | None = Form(None),
                 clip_seconds: float | None = Form(None), captions: bool | None = Form(None),
                 title: str | None = Form(None), caption_style: str | None = Form(None),
                 hook: bool | None = Form(None), progress_bar: bool | None = Form(None),
                 jump_cuts: bool | None = Form(None), zoom: bool | None = Form(None),
                 cover_intro: bool | None = Form(None), campaign: str | None = Form(None),
                 tease: bool | None = Form(None), replay: bool | None = Form(None), beat: bool | None = Form(None),
                 ranking: str | None = Form(None), spoken_language: str | None = Form(None),
                 captions_language: str | None = Form(None)):
    s = get_settings()
    try:
        opts = pipeline.clean_options(formats, clips, clip_seconds, captions, caption_style, hook, progress_bar,
                                      jump_cuts, zoom, cover_intro, campaign, tease, replay, beat, ranking,
                                      spoken_language, captions_language)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(415, f"unsupported file type {ext!r}")
    dst = s.raw_dir / f"{uuid.uuid4().hex[:8]}_{ingest.safe_name(Path(file.filename).stem)}{ext}"
    limit, written = s.max_upload_mb * 1024 * 1024, 0
    with dst.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            written += len(chunk)
            if written > limit:
                out.close()
                dst.unlink(missing_ok=True)
                raise HTTPException(413, f"file exceeds {s.max_upload_mb} MB")
            out.write(chunk)
    job_id = pipeline.submit("upload", file.filename, raw_path=dst, title=title or Path(file.filename).stem,
                             options=opts)
    return {"status": "processing", "job_id": job_id}


@app.post("/ingest/url", dependencies=[Depends(require_token)])
def ingest_url(body: UrlIn):
    return {"status": "processing",
            "job_id": pipeline.submit("url", str(body.url), title=body.title, options=body.options())}


@app.post("/ingest/live", dependencies=[Depends(require_token)])
def ingest_live(body: UrlIn):
    return {"status": "recording",
            "job_id": pipeline.submit("live", str(body.url), title=body.title, options=body.options())}


@app.post("/ingest/live/{job_id}/stop", dependencies=[Depends(require_token)])
def stop_live(job_id: str):
    store = get_store()
    if not store.get(job_id):
        raise HTTPException(404)
    store.update(job_id, meta={"stop_requested": True})
    return {"status": "stopping"}


def _live(job_id: str) -> dict:
    job = get_store().get(job_id)
    if not job or job["kind"] != "source" or not (job["source_type"] == "live" or (job["meta"].get("live"))):
        raise HTTPException(404)
    return job


@app.get("/api/live/{job_id}", dependencies=[Depends(require_token)])
def live_studio(job_id: str):
    """What the Live Studio shows of one stream: its state, its timeline and its moments."""
    job, store = _live(job_id), get_store()
    clips = store.children(job_id)
    return {"id": job_id, "title": job["title"], "source": job["source"], "status": job["status"], "error": stored_error(job["error"]),
            "options": pipeline.job_options(job), "stopping": bool(job["meta"].get("stop_requested")), "live": job["meta"].get("live"),
            "progress": job["meta"].get("progress"), "now": time.time(),
            "moments": [{"id": m["id"], "status": m["status"], "title": m["title"], "score": m["score"], "start_s": m["start_s"],
                         "end_s": m["end_s"], **m["meta"], "has_video": Path(m["raw_path"]).exists(),
                         "clips": [{"id": c["id"], "status": c["status"], "title": c["title"], "format": c["meta"].get("format"),
                                    "start_s": c["start_s"], "end_s": c["end_s"]} for c in clips if c["meta"].get("moment") == m["id"]]}
                        for m in store.moments(job_id)]}


@app.post("/api/live/{job_id}/mark", dependencies=[Depends(require_token)])
def live_mark(job_id: str):
    """Save what just happened as a moment."""
    if _live(job_id)["status"] != "recording":
        raise HTTPException(409, "This stream is not being watched now.")
    get_store().update(job_id, meta={"mark": {"at": time.time()}})
    return {"status": "marked"}


class PartIn(BaseModel):
    start_s: float = Field(ge=0, allow_inf_nan=False)
    end_s: float = Field(ge=0, allow_inf_nan=False)


@app.post("/api/live/moments/{moment_id}/clip", dependencies=[Depends(require_token)])
def live_clip(moment_id: str, body: PartIn):
    try:
        return {"clips": live.choose(moment_id, body.start_s, body.end_s)}
    except LookupError as e:
        raise HTTPException(404) from e
    except live.NotPossible as e:
        raise HTTPException(409, str(e)) from e


@app.post("/api/live/moments/{moment_id}/drop", dependencies=[Depends(require_token)])
def live_drop(moment_id: str):
    try:
        live.drop(moment_id)
    except LookupError as e:
        raise HTTPException(404) from e
    except live.NotPossible as e:
        raise HTTPException(409, str(e)) from e
    return {"status": "dropped"}


@app.get("/media/moment/{moment_id}.mp4", dependencies=[Depends(require_token)])
def moment_video(moment_id: str):
    m = get_store().get(moment_id)
    if not m or m["kind"] != "moment" or not Path(m["raw_path"]).exists():
        raise HTTPException(404)
    return FileResponse(m["raw_path"], media_type="video/mp4")


@app.get("/jobs/{job_id}", dependencies=[Depends(require_token)])
def job_status(job_id: str):
    store = get_store()
    job = store.get(job_id)
    if not job:
        raise HTTPException(404)
    return _with_clips(job)


class ApproveIn(BaseModel):
    publish_at: str | None = None  # ISO time; empty = now
    platforms: list[str] | None = None  # subset of connected platforms; empty = all of them
    force: bool = False  # publish now even if a similar clip from the same video just went out



@app.post("/jobs/{job_id}/approve", dependencies=[Depends(require_token)])
def approve(job_id: str, body: ApproveIn | None = None):
    body = body or ApproveIn()
    try:
        return {"result": pipeline.approve(job_id, body.publish_at or None, body.platforms or None,
                                           force=body.force)}
    except ValueError as e:
        raise HTTPException(422, f"Couldn't approve: {e}") from e


class EditIn(BaseModel):
    title: str | None = None
    hook: str | None = None
    caption: str | None = None
    cover_text: str | None = None
    cover_time: float | None = None
    cover_reset: bool = False


@app.patch("/jobs/{job_id}", dependencies=[Depends(require_token)])
def edit_job(job_id: str, body: EditIn):
    try:
        return {"result": pipeline.edit_clip(job_id, **body.model_dump())}
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@app.post("/jobs/{job_id}/cover", dependencies=[Depends(require_token)])
async def upload_cover(job_id: str, file: UploadFile = File(...)):
    data = await file.read(15 * 1024 * 1024 + 1)
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "cover image must be under 15 MB")
    if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[8:12] == b"WEBP"):
        raise HTTPException(415, "use a JPG, PNG or WebP image")
    try:
        return {"result": pipeline.edit_clip(job_id, cover_image=data)}
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


class CheckIn(BaseModel):
    url: HttpUrl


@app.post("/api/rights/check", dependencies=[Depends(require_token)])
def rights_check(body: CheckIn):
    from app.services import rights

    try:
        return rights.check_url(str(body.url))
    except Exception as e:
        raise HTTPException(502, f"Couldn't check that link: {report(e, 'rights check').message}") from e


class CampaignIn(BaseModel):
    id: str | None = None
    name: str | None = None
    marketplace: str | None = None
    url: str | None = None
    source_url: str | None = None
    cpm: float | None = None
    hashtags: str | None = None
    mention: str | None = None
    notes: str | None = None
    active: bool | None = None


@app.get("/api/campaigns", dependencies=[Depends(require_token)])
def list_campaigns():
    from app.utils import campaigns

    store = get_store()
    items = campaigns.load()
    published = store.by_status("published")
    for c in items:
        mine = [j for j in published if j["meta"].get("campaign") == c["id"]]
        c["clips"] = len(mine)
        c["views"] = sum((j["meta"].get("views_youtube") or 0) + (j["meta"].get("views_instagram") or 0) for j in mine)
        c["earnings_est"] = round(sum(j["meta"].get("earnings_est") or 0 for j in mine), 2)
        c["links"] = [{"clip": j["id"], "title": j["title"], **l} for j in mine for l in campaigns.post_links(j["meta"])]
    return {"campaigns": items, "marketplaces": campaigns.MARKETPLACES}


@app.post("/api/campaigns", dependencies=[Depends(require_token)])
def save_campaign(body: CampaignIn):
    from app.utils import campaigns

    try:
        return campaigns.upsert(body.model_dump())
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.delete("/api/campaigns/{cid}", dependencies=[Depends(require_token)])
def delete_campaign(cid: str):
    from app.utils import campaigns

    if not campaigns.delete(cid):
        raise HTTPException(404)
    return {"ok": True}


@app.post("/api/stats/refresh", dependencies=[Depends(require_token)])
def stats_refresh():
    return pipeline.refresh_stats()


class CompilationIn(BaseModel):
    clip_ids: list[str]
    title: str | None = None


@app.post("/api/compilation", dependencies=[Depends(require_token)])
def compilation(body: CompilationIn):
    """Merge 2+ finished clips into one new clip (waits for approval like any other)."""
    try:
        return {"job_id": pipeline.make_compilation(body.clip_ids, body.title or None, background=True)}
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/jobs/{job_id}/similar", dependencies=[Depends(require_token)])
def similar(job_id: str):
    """A clip from the same video that went out minutes ago (the UI warns before publishing)."""
    return {"similar": pipeline.similar_recent(job_id)}


@app.post("/api/youtube/make-public", dependencies=[Depends(require_token)])
def youtube_make_public(job_id: str | None = None):
    """Switch published clips (one, or all) to public on YouTube and report what YouTube says."""
    try:
        res = pipeline.make_youtube_public([job_id] if job_id else None)
    except Exception as e:
        raise HTTPException(502, report(e, "make public").message) from e
    return {"results": res, "public": sum(r["ok"] for r in res), "total": len(res)}


@app.get("/jobs/{job_id}/post", dependencies=[Depends(require_token)])
def post_preview(job_id: str):
    """Exactly what each platform will get (title, description, hashtags, tags)."""
    job = get_store().get(job_id)
    if not job or job["kind"] != "clip":
        raise HTTPException(404)
    from app.services.social_publisher import youtube_title

    short = job["meta"].get("format", "vertical") != "landscape" and float(job["meta"].get("duration") or 0) <= 180
    pkg = pipeline.post_package(job["title"] or "", job["meta"])
    return {**pkg, "title": youtube_title(pkg.get("title") or job["title"] or "Clip", short)}


@app.post("/jobs/{job_id}/reject", dependencies=[Depends(require_token)])
def reject(job_id: str):
    return {"result": pipeline.reject(job_id)}


class RerenderIn(BaseModel):
    caption_style: str | None = None
    hook: bool | None = None
    progress_bar: bool | None = None
    jump_cuts: bool | None = None
    zoom: bool | None = None
    cover_intro: bool | None = None
    tease: bool | None = None
    replay: bool | None = None
    beat: bool | None = None
    new_ai_text: bool = False  # ask the LLM for a fresh title/hook/caption


@app.post("/jobs/{job_id}/rerender", dependencies=[Depends(require_token)])
def rerender(job_id: str, body: RerenderIn | None = None):
    """Make a clip again (e.g. after a fix, or with another caption style). Same moment, same format."""
    store = get_store()
    job = store.get(job_id)
    if not job or job["kind"] != "clip":
        raise HTTPException(404)
    if job["status"] in ("rendering", "publishing", "published", "queued"):
        raise HTTPException(409, f"clip is {job['status']}")
    if not Path(job["raw_path"] or "").exists():
        raise HTTPException(409, "The video this clip was cut from was deleted.")
    changes = {}
    if body:
        try:
            changes = pipeline.clean_options(caption_style=body.caption_style, hook=body.hook,
                                             progress_bar=body.progress_bar, jump_cuts=body.jump_cuts,
                                             zoom=body.zoom, cover_intro=body.cover_intro, tease=body.tease,
                                             replay=body.replay, beat=body.beat)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if body.new_ai_text:
            changes.update(llm_refresh=True, title_locked=False, hook_custom=None, caption_custom=None)
    store.update(job_id, status="queued", error=None, meta=changes)
    pipeline._dispatch("render_clip_task", job_id)
    return {"status": "rendering"}


@app.post("/jobs/{job_id}/retry", dependencies=[Depends(require_token)])
def retry(job_id: str):
    """Re-run a failed clip: re-render if it never rendered, otherwise re-publish missing platforms."""
    store = get_store()
    job = store.get(job_id)
    if not job or job["status"] != "failed":
        raise HTTPException(409, "only failed jobs can be retried")
    if job["kind"] == "clip" and job.get("output_path") and Path(job["output_path"]).exists():
        store.transition(job_id, "failed", "publishing", error=None)
        pipeline._dispatch("publish_clip_task", job_id)
    elif job["kind"] == "clip":
        pipeline._dispatch("render_clip_task", job_id)
    else:
        store.update(job_id, meta={"stop_requested": False})  # an earlier "Stop watching" is over
        store.transition(job_id, "failed", "queued", error=None)
        pipeline._dispatch("record_live_task" if job["source_type"] == "live" else "ingest_source_task", job_id)
    return {"status": "retrying"}


@app.post("/telegram-webhook")
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str = Header(default="")):
    secret = get_settings().telegram_webhook_secret
    if not secret or not hmac.compare_digest(x_telegram_bot_api_secret_token, secret):
        raise HTTPException(401)
    update = await request.json()
    result = telegram_bot.handle_update(update, pipeline.approve, pipeline.reject, pipeline.submit_link,
                                        pipeline.edit_clip, pipeline.check_text)
    return {"ok": True, "result": result}


@app.get("/api/publishing", dependencies=[Depends(require_token)])
def publishing_status():
    from app.services.social_publisher import publishers_configured
    from app.utils.auth_helpers import facebook_page, instagram_user_id, youtube_client_secrets_path

    st = publishers_configured()
    return {**st, "youtube_client_uploaded": youtube_client_secrets_path().exists(),
            "facebook_page_id": facebook_page()[0],
            "tiktok_privacy": get_settings().tiktok_privacy,
            "instagram_user_id": instagram_user_id(), "youtube_privacy": get_settings().youtube_privacy}


@app.post("/api/publishing/youtube/client", dependencies=[Depends(require_token)])
async def youtube_client(file: UploadFile = File(...)):
    import json

    from app.utils.auth_helpers import youtube_client_secrets_path

    raw = await file.read(200_000)
    try:
        data = json.loads(raw)
        assert "installed" in data or "web" in data
    except Exception:
        raise HTTPException(422, "That isn't a Google OAuth client JSON (expected an 'installed' or 'web' client)") from None
    path = get_settings().secrets_dir / "client_secret.json"
    write_private(path, raw)
    return {"ok": True, "type": "desktop" if "installed" in data else "web", "saved": youtube_client_secrets_path().exists()}


@app.get("/auth/youtube", dependencies=[Depends(require_token)])
def auth_youtube(request: Request):
    """Start Google sign-in. Works for a local install (redirect to localhost)."""
    from app.utils import auth_helpers

    redirect = str(request.url_for("auth_youtube_callback"))
    try:
        return RedirectResponse(auth_helpers.youtube_auth_url(redirect))
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@app.get("/auth/youtube/callback", name="auth_youtube_callback", response_class=HTMLResponse)
def auth_youtube_callback(request: Request, state: str = "", error: str = ""):
    from app.utils import auth_helpers

    if error:
        return f"<p>YouTube sign-in was cancelled ({html.escape(error[:200])}). You can close this tab.</p>"
    try:
        auth_helpers.youtube_finish(state, str(request.url))
    except Exception as e:
        return HTMLResponse(f"<p>YouTube sign-in failed: {html.escape(report(e, 'YouTube sign-in').message)}</p>", status_code=400)
    return "<p>✅ YouTube connected. You can close this tab and go back to ClipForge.</p>"


class InstagramIn(BaseModel):
    user_id: str
    access_token: str
    app_id: str = ""
    app_secret: str = ""


@app.post("/api/publishing/instagram", dependencies=[Depends(require_token)])
def instagram_setup(body: InstagramIn):
    import httpx

    from app.utils.auth_helpers import save_instagram

    s = get_settings()
    try:
        r = httpx.get(f"https://graph.facebook.com/{s.graph_api_version}/{body.user_id}",
                      params={"fields": "username", "access_token": body.access_token}, timeout=20)
        if r.status_code != 200:
            raise HTTPException(422, f"Instagram rejected these details: {r.text[:300]}")
        info = r.json()
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't reach Instagram: {e}") from e
    save_instagram(body.user_id, body.access_token, body.app_id, body.app_secret)
    return {"ok": True, "username": info.get("username")}


class FacebookIn(BaseModel):
    page_id: str
    page_token: str


@app.post("/api/publishing/facebook", dependencies=[Depends(require_token)])
def facebook_setup(body: FacebookIn):
    import httpx

    from app.utils.auth_helpers import save_facebook

    s = get_settings()
    try:
        r = httpx.get(f"https://graph.facebook.com/{s.graph_api_version}/{body.page_id.strip()}",
                      params={"fields": "name", "access_token": body.page_token.strip()}, timeout=20)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't reach Facebook: {e}") from e
    if r.status_code != 200:
        raise HTTPException(422, f"Facebook rejected these details: {r.text[:300]}")
    save_facebook(body.page_id, body.page_token)
    return {"ok": True, "name": r.json().get("name")}


class TikTokIn(BaseModel):
    client_key: str
    client_secret: str = ""
    access_token: str
    refresh_token: str = ""


@app.post("/api/publishing/tiktok", dependencies=[Depends(require_token)])
def tiktok_setup(body: TikTokIn):
    import httpx

    from app.utils.auth_helpers import save_tiktok

    try:
        r = httpx.get("https://open.tiktokapis.com/v2/user/info/", params={"fields": "display_name"},
                      headers={"Authorization": f"Bearer {body.access_token.strip()}"}, timeout=20)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't reach TikTok: {e}") from e
    if r.status_code != 200:
        raise HTTPException(422, f"TikTok rejected this token: {r.text[:300]}")
    save_tiktok(body.client_key, body.client_secret, body.access_token, body.refresh_token)
    return {"ok": True, "display_name": ((r.json().get("data") or {}).get("user") or {}).get("display_name")}
