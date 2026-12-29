"""How a clip gets onto each platform, so that it is there once, whatever breaks on the way.

Every publisher can be started again at any moment. It finds what it has reached in `job.progress`:
  * ids of the platform are saved as soon as they are known;
  * `job.commit()` saves "sent" just BEFORE the one request that makes the post appear;
  * once "sent" is saved, that request is never blindly repeated: the platform is asked first what became of it.
What can't be found out ends as Unclear, and a person looks.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.modules.social.platforms import google, meta, tiktok
from app.modules.social.platforms.base import PlatformError, Refused, Tokens, Unavailable, address, client

log = logging.getLogger(__name__)
MB = 1024 * 1024
PIECE = 8 * MB  # YouTube wants multiples of 256 KB


class Unclear(PlatformError):
    """Nobody can say whether the post is out. Trying again could post it twice."""


class Wait(Exception):
    """The platform is still working on it."""

    def __init__(self, seconds: int = 15):
        self.seconds = seconds


@dataclass
class Out:
    external_id: str | None
    link: str | None = None
    visibility: str | None = None


@dataclass
class Sending:
    account: str  # the platform's id of the account
    tokens: Tokens = field(repr=False)
    texts: dict
    options: dict
    size: int
    read: Callable[[int, int], bytes]  # offset, length
    cover: Callable[[], bytes] | None
    progress: dict
    _save: Callable[[dict], None]

    def save(self, **news: Any) -> None:
        """Also says that this worker is alive. Raises when somebody else has taken over."""
        self.progress = {k: v for k, v in {**self.progress, **news}.items() if v is not None}
        self._save(self.progress)

    def commit(self) -> None:
        self.save(sent=True)

    @property
    def sent(self) -> bool:
        return bool(self.progress.get("sent"))

    def pieces(self) -> Iterator[bytes]:
        for start in range(0, self.size, PIECE):
            yield self.read(start, min(PIECE, self.size - start))
            self.save()


def send(method: str, url: str, name: str, **kw: Any) -> httpx.Response:
    """One request. Unavailable means that nobody knows whether it arrived."""
    try:
        with client(timeout=120) as c:
            r = c.request(method, address(url), **kw)
    except httpx.HTTPError as e:
        raise Unavailable(f"{name} could not be reached.") from e
    if r.status_code >= 500 or r.status_code == 429:
        raise Unavailable(f"{name} is not available right now.")
    return r


def _json(r: httpx.Response) -> dict:
    try:
        d = r.json()
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


# ---------------------------------------------------------------- YouTube
YT_UPLOAD = "https://www.googleapis.com/upload/youtube/v3"


def youtube(job: Sending) -> Out:
    """A resumable upload. The video appears when its last piece arrives, and the upload's address then answers with the
    video's id, however often it is asked."""
    if not (video_id := job.progress.get("id")):
        video_id = _yt_upload(job)
        job.save(id=video_id)
    if job.cover and not job.progress.get("cover"):
        job.save(cover=True)  # one try: channels without a confirmed phone number may not set it
        try:
            send("POST", f"{YT_UPLOAD}/thumbnails/set", "YouTube", params={"videoId": video_id}, content=job.cover(),
                 headers={**_bearer(job), "Content-Type": "image/jpeg"})
        except PlatformError as e:
            log.info("no cover for a YouTube video: %s", e)
    seen = None
    try:  # it is out; what follows is only for our information
        r = send("GET", f"{google.API}/videos", "YouTube", params={"part": "status", "id": video_id}, headers=_bearer(job))
        seen = (_json(r).get("items") or [{}])[0].get("status", {}).get("privacyStatus")
    except PlatformError as e:
        log.info("a YouTube video's visibility could not be read: %s", e)
    return Out(video_id, f"https://www.youtube.com/watch?v={video_id}", seen)


def _bearer(job: Sending) -> dict:
    return {"Authorization": f"Bearer {job.tokens.access}"}


def _yt_upload(job: Sending) -> str:
    offset = 0
    if session := job.progress.get("session"):
        r = send("PUT", session, "YouTube", headers={"Content-Range": f"bytes */{job.size}", "Content-Length": "0"})
        if r.status_code in (200, 201):
            return _json(r)["id"]
        if r.status_code != 308:  # the upload is gone
            if job.sent:
                raise Unclear("YouTube does not remember this upload.")
            job.save(session=None)
            raise Wait(1)
        offset = _yt_next(r)
    else:
        t, o = job.texts, job.options
        r = send("POST", f"{YT_UPLOAD}/videos", "YouTube", params={"uploadType": "resumable", "part": "snippet,status"},
                 headers={**_bearer(job), "X-Upload-Content-Length": str(job.size), "X-Upload-Content-Type": "video/mp4"},
                 json={"snippet": {"title": t["title"], "description": t["text"], "tags": t["tags"], "categoryId": t["category"]},
                       "status": {"privacyStatus": o["visibility"], "selfDeclaredMadeForKids": o["made_for_kids"]}})
        google.check_answer(r.status_code, _json(r))
        session = r.headers["Location"]
        job.save(session=session)
    while True:
        piece = job.read(offset, min(PIECE, job.size - offset))
        if offset + len(piece) >= job.size:
            job.commit()
        else:
            job.save()
        r = send("PUT", session, "YouTube", content=piece,
                 headers={"Content-Range": f"bytes {offset}-{offset + len(piece) - 1}/{job.size}"})
        if r.status_code in (200, 201):
            return _json(r)["id"]
        if r.status_code in (404, 410):
            raise Unclear("YouTube does not remember this upload.")
        if r.status_code != 308:
            google.check_answer(r.status_code, _json(r))
            raise Unclear("YouTube gave an unexpected answer.")
        offset = _yt_next(r)


def _yt_next(r: httpx.Response) -> int:
    return int(r.headers["Range"].rpartition("-")[2]) + 1 if "Range" in r.headers else 0


# ---------------------------------------------------------------- Meta
def _graph(job: Sending, method: str, path: str, **kw: Any) -> dict:
    r = send(method, meta.graph(path), "Meta", headers=_bearer(job), **kw)
    d = _json(r)
    meta.check_answer(r.status_code, d)
    return d


def _meta_bytes(job: Sending, kind: str, upload_id: str) -> None:
    url = meta.graph(upload_id).replace("graph.facebook.com", f"rupload.facebook.com/{kind}")
    r = send("POST", url, "Meta", content=job.pieces(), headers={
        "Authorization": f"OAuth {job.tokens.access}", "offset": "0", "file_size": str(job.size),
        "Content-Length": str(job.size)})
    d = _json(r)
    meta.check_answer(r.status_code, d)
    if not d.get("success"):
        raise Unavailable("Meta did not take the video.")


def instagram(job: Sending) -> Out:
    """A container is filled, processed, and then published. It can be published only once, and it knows whether it was."""
    p = job.progress
    if p.get("id"):
        return _ig_out(job, p["id"])
    if not p.get("uploaded"):  # a half-filled container is left behind, and ends by itself after a day
        made = _graph(job, "POST", f"{job.account}/media", data={
            "media_type": "REELS", "upload_type": "resumable", "caption": job.texts["text"], "share_to_feed": "true"})["id"]
        job.save(container=made, since=datetime.now(UTC).isoformat())
        _meta_bytes(job, "ig-api-upload", made)
        job.save(uploaded=True)
    container = job.progress["container"]
    now = _graph(job, "GET", container, params={"fields": "status_code,status"})
    code = now.get("status_code")
    if code == "PUBLISHED":
        found = _ig_find(job)
        return _ig_out(job, found) if found else Out(None, None, "public")
    if code in ("ERROR", "EXPIRED"):  # both say that it was not published
        raise Refused(f"Instagram could not process the video. {now.get('status') or ''}".strip()[:300])
    if code != "FINISHED":
        raise Wait
    again = job.sent
    job.commit()
    try:
        media_id = _graph(job, "POST", f"{job.account}/media_publish", data={"creation_id": container})["id"]
    except Refused as e:
        if again:  # it may be refused because the first time worked
            raise Unclear(str(e)) from e
        raise
    job.save(id=media_id)
    return _ig_out(job, media_id)


def _ig_find(job: Sending) -> str | None:
    """The answer with the id was lost. The container says that it was published, so look for it among the newest."""
    since = datetime.fromisoformat(job.progress["since"]) - timedelta(minutes=2)
    d = _graph(job, "GET", f"{job.account}/media", params={"fields": "id,caption,timestamp", "limit": "25"})
    same = [m["id"] for m in d.get("data") or [] if (m.get("caption") or "").strip() == job.texts["text"].strip()
            and datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z") >= since]
    return same[0] if len(same) == 1 else None


def _ig_out(job: Sending, media_id: str) -> Out:
    return Out(media_id, _link(job, media_id, "permalink"), "public")


def _link(job: Sending, post_id: str, name: str) -> str | None:
    try:
        link = _graph(job, "GET", post_id, params={"fields": name}).get(name)
    except PlatformError as e:
        log.info("a post's address could not be read: %s", e)
        return None
    return f"https://www.facebook.com{link}" if link and link.startswith("/") else link


def facebook(job: Sending) -> Out:
    """The reel has its id from the start, so finishing it twice can't make a second one."""
    if not job.progress.get("uploaded"):
        reel = _graph(job, "POST", f"{job.account}/video_reels", data={"upload_phase": "start"})["video_id"]
        job.save(reel=reel)
        _meta_bytes(job, "video-upload", reel)
        job.save(uploaded=True)
    reel = job.progress["reel"]
    if job.sent:
        now = _graph(job, "GET", reel, params={"fields": "status"}).get("status") or {}
        phase = (now.get("publishing_phase") or {}).get("status")
        if now.get("video_status") == "error":
            why = [e.get("message") for k in ("uploading_phase", "processing_phase", "publishing_phase")
                   for e in (now.get(k) or {}).get("errors") or []]
            raise Refused(f"Facebook could not process the video. {'; '.join(filter(None, why))}".strip()[:300])
        if now.get("video_status") == "ready" or phase == "complete":
            return Out(reel, _link(job, reel, "permalink_url"), "public")
        if phase != "not_started":
            raise Wait
    job.commit()
    _graph(job, "POST", f"{job.account}/video_reels", data={
        "upload_phase": "finish", "video_id": reel, "video_state": "PUBLISHED", "description": job.texts["text"]})
    raise Wait(5)


# ---------------------------------------------------------------- TikTok
TT_PIECE = 10 * MB
TT_WHY = {"duration_check": "The video is too long for this account.", "file_format_check_failed": "TikTok can't read this file.",
          "picture_size_check_failed": "TikTok does not take this picture size.",
          "frame_rate_check_failed": "TikTok does not take this frame rate.",
          "spam_risk_too_many_posts": "This account has reached TikTok's daily number of posts.",
          "spam_risk_user_banned_from_posting": "TikTok does not let this account post.",
          "publish_cancelled": "It was cancelled in TikTok."}


def _tt(job: Sending, path: str, **body: Any) -> dict:
    r = send("POST", f"{tiktok.API}/post/publish/{path}/", "TikTok", headers=_bearer(job), json=body)
    d = _json(r)
    tiktok.check_answer(r.status_code, d)
    return d.get("data") or {}


def creator(tokens: Tokens) -> dict:
    """What this account may do right now. TikTok wants it to be asked before each post."""
    return _tt(Sending("", tokens, {}, {}, 0, lambda *_: b"", None, {}, lambda _: None), "creator_info/query")


def tiktok_video(job: Sending) -> Out:
    """The video appears by itself when its last piece has arrived. The id of the upload knows what became of it."""
    if not job.sent:
        o = job.options
        if o["visibility"] not in creator(job.tokens).get("privacy_level_options", []):
            raise Refused("TikTok does not offer this visibility for this account any more. Choose another one.")
        size = job.size if job.size <= 64 * MB else TT_PIECE
        count = max(1, job.size // size)
        d = _tt(job, "video/init", post_info={
            "title": job.texts["text"], "privacy_level": o["visibility"], "disable_comment": not o["comments"],
            "disable_duet": not o["duet"], "disable_stitch": not o["stitch"], "brand_organic_toggle": o["own_brand"],
            "brand_content_toggle": o["paid_partnership"]},
            source_info={"source": "FILE_UPLOAD", "video_size": job.size, "chunk_size": size, "total_chunk_count": count})
        job.save(publish_id=d["publish_id"], url=d["upload_url"], last=(count - 1) * size)
        for i in range(count - 1):
            _tt_bytes(job, i * size, size)
            job.save()
        job.commit()
        _tt_bytes(job, job.progress["last"], job.size - job.progress["last"])
        raise Wait(5)
    try:
        now = _tt(job, "status/fetch", publish_id=job.progress["publish_id"])
    except Refused as e:
        raise Unclear("TikTok does not remember this upload.") from e
    state = now.get("status")
    if state == "PUBLISH_COMPLETE":
        ids = now.get("publicaly_available_post_id") or now.get("publicly_available_post_id") or []  # TikTok's own spelling
        found = str(ids[0]) if ids else None
        return Out(found, _tt_link(job, found) if found else None, job.options["visibility"])
    if state == "FAILED":
        why = str(now.get("fail_reason") or "")
        raise Refused(TT_WHY.get(why) or f"TikTok could not post the video: {why}"[:300])
    if state == "PROCESSING_UPLOAD":  # the last piece got lost on the way. The same upload takes it once
        try:
            _tt_bytes(job, job.progress["last"], job.size - job.progress["last"])
        except Refused as e:
            log.info("TikTok did not take the last piece again: %s", e)
    raise Wait


def _tt_bytes(job: Sending, start: int, length: int) -> None:
    def pieces() -> Iterator[bytes]:
        for at in range(start, start + length, PIECE):
            yield job.read(at, min(PIECE, start + length - at))
            job.save()
    r = send("PUT", job.progress["url"], "TikTok", content=pieces(), headers={
        "Content-Type": "video/mp4", "Content-Length": str(length),
        "Content-Range": f"bytes {start}-{start + length - 1}/{job.size}"})
    if r.status_code >= 400:
        raise Refused(f"TikTok did not take the video ({r.status_code}).")


def _tt_link(job: Sending, post_id: str) -> str | None:
    try:
        r = send("POST", f"{tiktok.API}/video/query/", "TikTok", headers=_bearer(job), params={"fields": "id,share_url"},
                 json={"filters": {"video_ids": [post_id]}})
        return ((_json(r).get("data") or {}).get("videos") or [{}])[0].get("share_url")
    except PlatformError as e:
        log.info("a TikTok video's address could not be read: %s", e)
        return None


PUBLISH = {"youtube": youtube, "instagram": instagram, "facebook": facebook, "tiktok": tiktok_video}
