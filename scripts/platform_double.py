"""Stand-ins for YouTube, Instagram, Facebook, TikTok and Razorpay, for the tests and for trying ClipForge out.

They speak as much of the real interfaces as app/modules/social uses, written from the platforms' documentation. They
can't show that the real platforms accept what ClipForge sends: that needs registered apps and real accounts.

Anyone can sign in with any name. "acme" then has the channel "acme TV", the Page "acme Page" with @acme, and so on.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import itertools
import json
import re
import threading
import time
from collections import Counter
from urllib.parse import urlencode

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Route


class World:
    """What the platforms know. Tests look into it and change it."""
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.n = itertools.count(1)
        self.codes: dict[str, dict] = {}
        self.live: dict[str, tuple[str, str]] = {}   # token: (provider, login)
        self.revoked: set[str] = set()               # logins that withdrew the permission
        self.given_back: list[str] = []              # permissions that ClipForge itself withdrew
        self.scopes: dict[str, str] = {}             # login: what they agreed to, when not to everything
        self.down: set[str] = set()                  # hosts that answer 503
        self.meta_ends: dict[str, int] = {}          # login: when data access ends
        self.sessions: dict[str, dict] = {}          # uploads that are under way
        self.posts: list[dict] = []
        self.changed: list[dict] = []  # what was sent to change a YouTube video
        self.calls: Counter[str] = Counter()
        self.lose_answer: set[str] = set()           # steps that work, but whose answer never arrives
        self.refuse: dict[str, tuple[int, dict]] = {}  # steps that answer this instead
        self.numbers: dict[str, dict] = {}           # post id: views and so on
        self.drive: dict[str, dict] = {}             # file id: {login, name, mimeType, data, canDownload}
        self.picked: set[tuple[str, str]] = set()    # (login, file id): all that the permission drive.file opens
        self.plans: dict[str, dict] = {}             # Razorpay's
        self.subs: dict[str, dict] = {}
        self.invoices: list[dict] = []
        self.shop = ""                               # where ClipForge listens to Razorpay's messages
        self.here = getattr(self, "here", "")        # this server's own address
        self.cut: list[int] = []                     # the next downloads break off after so many bytes

    def new(self, kind: str) -> str:
        return f"{kind}{next(self.n)}"

    def token(self, kind: str, provider: str, login: str) -> str:
        t = self.new(f"{kind}-{login}-")
        self.live[t] = provider, login
        return t


w = World()


def reset() -> None:
    w.__init__()


def _login(request: Request, provider: str) -> str | None:
    """Whose token this is, or None when it doesn't work."""
    token = request.headers.get("authorization", "").rpartition(" ")[2]
    owner = w.live.get(token)
    return owner[1] if owner and owner[0] == provider and owner[1] not in w.revoked else None


def _step(name: str, done: Response) -> Response:
    """The step has happened. Its answer may get lost."""
    w.calls[name] += 1
    if name in w.lose_answer:
        w.lose_answer.discard(name)
        return Response("lost", 502)
    return done


def _refused(name: str) -> Response | None:
    if name in w.refuse:
        status, body = w.refuse.pop(name)
        return JSONResponse(body, status)
    return None


# ---------------------------------------------------------------- signing in
def sign_in(request: Request, provider: str, name: str) -> Response:
    q = dict(request.query_params)
    login = q.pop("login", None)
    back, state = q["redirect_uri"], q["state"]
    if q.pop("deny", None):
        return RedirectResponse(f"{back}?{urlencode({'error': 'access_denied', 'state': state})}", 302)
    if login:
        code = w.new("code")
        w.codes[code] = {"provider": provider, "login": login.strip().lower(), **q}
        return RedirectResponse(f"{back}?{urlencode({'code': code, 'state': state})}", 302)
    hidden = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">' for k, v in q.items())
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><title>{name} (stand-in)</title>
        <h1>{name} stand-in</h1><p>This is not {name}. It is a part of ClipForge's tests, and asks for no password.</p>
        <form>{hidden}<label>Sign in as <input name="login" required></label> <button>Allow</button>
        <button name="deny" value="1" formnovalidate>Cancel</button></form></html>""")


def _use_code(form: dict, provider: str) -> str | None:
    found = w.codes.pop(form.get("code", ""), None)
    ok = found and found["provider"] == provider and found["redirect_uri"] == form.get("redirect_uri")
    return found["login"] if ok and found["login"] not in w.revoked else None


# ---------------------------------------------------------------- Google and YouTube
def _google_error(status: int, reason: str) -> Response:
    return JSONResponse({"error": {"code": status, "message": reason, "errors": [{"reason": reason}]}}, status)


async def google(request: Request, path: str) -> Response:
    if path == "o/oauth2/v2/auth":
        return sign_in(request, "google", "Google")
    if path == "revoke":
        w.given_back.append((await request.form())["token"])
        return _step("give back", JSONResponse({}))
    if path == "token":
        form = dict(await request.form())
        if form["grant_type"] == "refresh_token":
            login = (w.live.get(form["refresh_token"]) or (None, None))[1]
            more, asked = {}, ""
        else:
            asked = w.codes.get(form["code"], {}).get("scope", "")
            login = _use_code(form, "google")
            more = {"refresh_token": w.token("refresh", "google", login)} if login else {}
        if not login or login in w.revoked:
            return JSONResponse({"error": "invalid_grant"}, 400)
        return JSONResponse({"access_token": w.token("access", "google", login), "expires_in": 3599, "token_type": "Bearer",
                             "scope": w.scopes.get(login, asked), **more})
    if path.startswith("drive/v3/"):
        return _drive(request, path.removeprefix("drive/v3/"))

    upload = path == "upload/youtube/v3/videos"
    if upload and (sid := request.query_params.get("upload_id")):
        return await _youtube_bytes(request, sid)
    login = _login(request, "google")
    if not login:
        return _google_error(401, "authError")
    if path == "youtube/v3/channels":
        return JSONResponse({"items": [] if login == "nobody" else [{"id": f"UC-{login}", "snippet": {"title": f"{login} TV"}}]})
    if upload:
        if r := _refused("youtube.start"):
            return r
        sid = w.new("up")
        w.sessions[sid] = {"login": login, "body": await request.json(), "total": int(request.headers["x-upload-content-length"]), "data": b""}
        return _step("youtube.start", Response(headers={
            "Location": f"https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id={sid}"}))
    if path == "upload/youtube/v3/thumbnails/set":
        w.calls["youtube.thumbnail"] += 1
        return JSONResponse({"items": [{}]})
    if path == "v2/reports":  # YouTube Analytics
        if "yt-analytics.readonly" not in w.scopes.get(login, "yt-analytics.readonly"):
            return _google_error(403, "insufficientPermissions")
        names = ["video", *request.query_params["metrics"].split(",")]
        ids = request.query_params["filters"].removeprefix("video==").split(",")
        return JSONResponse({"columnHeaders": [{"name": n} for n in names], "rows": [
            [p["id"], *(w.numbers[p["id"]].get(n, 0) for n in names[1:])]
            for p in w.posts if p["login"] == login and p["id"] in ids and "views" in w.numbers.get(p["id"], {})]})
    if path == "youtube/v3/videos" and request.method == "PUT":
        if "youtube.force-ssl" not in w.scopes.get(login, "youtube.force-ssl"):
            return _google_error(403, "insufficientPermissions")
        body = await request.json()
        post = next((p for p in w.posts if p["platform"] == "youtube" and p["login"] == login and p["id"] == body["id"]), None)
        if post is None:
            return _google_error(404, "videoNotFound")
        if post.get("locked"):
            return _google_error(403, "forbiddenPrivacySetting")
        w.changed.append(body)
        post["visibility"] = body["status"]["privacyStatus"]
        return JSONResponse({"id": body["id"], "status": body["status"]})
    if path == "youtube/v3/videos":
        ids = request.query_params["id"].split(",")
        return JSONResponse({"items": [{
            "id": p["id"], "status": {"privacyStatus": p["visibility"], "uploadStatus": "processed", "license": "youtube", "embeddable": False}, "snippet": {"title": p["title"]},
            "statistics": w.numbers.get(p["id"], {"viewCount": "0", "likeCount": "0", "commentCount": "0"})}
            for p in w.posts if p["platform"] == "youtube" and p["id"] in ids]})
    return _google_error(404, "notFound")


async def _youtube_bytes(request: Request, sid: str) -> Response:
    up = w.sessions.get(sid)
    if up is None:
        return _google_error(404, "notFound")
    data = await request.body()
    span = request.headers["content-range"].removeprefix("bytes ").split("/")[0]
    if span != "*":
        if int(span.split("-")[0]) != len(up["data"]):
            return _google_error(400, "badOffset")
        up["data"] += data
        w.calls["youtube.bytes"] += 1
        if "youtube.bytes" in w.lose_answer:
            w.lose_answer.discard("youtube.bytes")
            return Response("lost", 502)
    if len(up["data"]) < up["total"]:
        return Response(status_code=308, headers={"Range": f"bytes=0-{len(up['data']) - 1}"} if up["data"] else {})
    if "post" not in up:
        s, st = up["body"]["snippet"], up["body"]["status"]
        up["post"] = _publish("youtube", up["login"], f"UC-{up['login']}", s["title"], st["privacyStatus"], up["data"],
                              description=s["description"], tags=s.get("tags", []))
    answer = JSONResponse({"id": up["post"]["id"], "status": {"privacyStatus": up["post"]["visibility"]}}, 201)
    return _step("youtube.publish", answer) if span != "*" else answer


def _publish(platform: str, login: str, account: str, title: str, visibility: str, data: bytes, **more) -> dict:
    post = {"platform": platform, "id": w.new(f"{platform}-"), "login": login, "account": account, "title": title,
            "visibility": visibility, "bytes": len(data), "at": time.time(), **more}
    w.posts.append(post)
    return post


# ---------------------------------------------------------------- Google Drive
def _drive(request: Request, path: str) -> Response:
    login = _login(request, "google")
    if not login:
        return _google_error(401, "authError")
    if path == "about":
        return JSONResponse({"user": {"emailAddress": f"{login}@gmail.com"}})
    file_id = path.removeprefix("files/")
    f = w.drive.get(file_id)
    if f is None or (login, file_id) not in w.picked:
        return _google_error(404, "notFound")
    if r := _refused("drive.file"):
        return r
    if request.query_params.get("alt") != "media":
        return JSONResponse({"id": file_id, "name": f["name"], "mimeType": f["mimeType"], "size": str(len(f["data"])),
                             "md5Checksum": hashlib.md5(f["data"], usedforsecurity=False).hexdigest(),
                             "capabilities": {"canDownload": f["canDownload"]}})
    if not f["canDownload"]:
        return _google_error(403, "cannotDownloadFile")
    start = int(re.fullmatch(r"bytes=(\d+)-", request.headers["range"])[1])
    w.calls["drive.bytes"] += 1
    data = f["data"][start:]
    headers = {"Content-Range": f"bytes {start}-{len(f['data']) - 1}/{len(f['data'])}"}
    if not w.cut:
        return Response(data, 206, headers)
    part = data[:w.cut.pop(0)]

    async def breaks_off():
        yield part
        raise ConnectionError("on purpose")
    return StreamingResponse(breaks_off(), 206, {**headers, "Content-Length": str(len(data))})


def add_to_drive(login: str, name: str, data: bytes, kind: str = "video/mp4", can_download: bool = True) -> str:
    file_id = w.new(f"file-{login}-")
    w.drive[file_id] = {"login": login, "name": name, "mimeType": kind, "data": data, "canDownload": can_download}
    return file_id


# As much of the script as web/src/drive uses. The window itself is a page of docs.google.com in a frame, as in reality.
PICKER_SCRIPT = """
window.gapi = { load: (name, then) => setTimeout(typeof then === 'function' ? then : then.callback, 10) }
class View { constructor(id) { this.id = id } setIncludeFolders() { return this } setSelectFolderEnabled() { return this }
  setMode() { return this } setEnableDrives() { return this } setMimeTypes(m) { this.kinds = m; return this } }
class PickerBuilder {
  addView(v) { this.kinds ??= v.kinds; return this } enableFeature() { return this } setOrigin() { return this }
  setTitle(t) { return this } setSize() { return this } setOAuthToken(t) { this.token = t; return this }
  setDeveloperKey(k) { this.key = k; return this } setAppId(a) { this.app = a; return this }
  setCallback(f) { this.then = f; return this }
  build() {
    const frame = document.createElement('iframe'), origin = new URL(PLACE).origin
    frame.title = 'Google Drive stand-in'
    frame.style.cssText = 'position:fixed;inset:10%;width:80%;height:80%;background:#fff;border:1px solid #888;z-index:9'
    frame.src = PLACE + 'docs.google.com/picker?' + new URLSearchParams({ token: this.token, key: this.key, app: this.app, kinds: this.kinds })
    addEventListener('message', (e) => {
      if (e.origin !== origin || e.source !== frame.contentWindow) return
      frame.remove()
      this.then(e.data)
    })
    return { setVisible: () => document.body.append(frame), dispose: () => frame.remove() }
  }
}
window.google = { picker: { PickerBuilder, DocsView: View, ViewId: { DOCS_VIDEOS: 'v' }, DocsViewMode: { LIST: 'list' },
  Feature: { MULTISELECT_ENABLED: 1, SUPPORT_DRIVES: 2 }, Action: { PICKED: 'picked', CANCEL: 'cancel' } } }
"""


def picker_script(request: Request) -> Response:
    return Response(PICKER_SCRIPT.replace("PLACE", json.dumps(str(request.base_url))), media_type="text/javascript")


async def picker(request: Request, path: str) -> Response:
    q = {**request.query_params}
    login = (w.live.get(q["token"]) or (0, None))[1]
    if path == "picked":
        ids = [i for i in q["ids"].split(",") if i in w.drive]
        if q["app"] == SETTINGS["GOOGLE_CLIENT_ID"].split("-")[0]:  # without the app's id nothing is opened to it
            w.picked |= {(login, i) for i in ids}
        return JSONResponse([{"id": i, "name": w.drive[i]["name"]} for i in ids])
    if not login or q["key"] != SETTINGS["GOOGLE_PICKER_KEY"]:
        return HTMLResponse("The API developer key is invalid.")
    kinds = q["kinds"].split(",")
    rows = "".join(f'<p><label><input type="checkbox" value="{i}"> {html.escape(f["name"])}</label></p>'
                   for i, f in w.drive.items() if f["login"] in (login, "everyone") and f["mimeType"] in kinds)
    args = json.dumps({"token": q["token"], "app": q["app"]}).replace("<", "\\u003c")
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><title>Google Drive (stand-in)</title><h1>Drive of {html.escape(login)}</h1>
        {rows or "<p>No videos</p>"}<button id="ok">Select</button> <button id="no">Cancel</button><script>
        ok.onclick = async () => {{
          const ids = [...document.querySelectorAll(':checked')].map((x) => x.value).join()
          const docs = await (await fetch('/docs.google.com/picked?' + new URLSearchParams({{ ids, ...{args} }}))).json()
          parent.postMessage({{ action: 'picked', docs }}, '*')
        }}
        no.onclick = () => parent.postMessage({{ action: 'cancel' }}, '*')</script></html>""")


# ---------------------------------------------------------------- Meta
def _meta_error(code: int, message: str, status: int = 400) -> Response:
    return JSONResponse({"error": {"message": message, "code": code}}, status)


def _reel(p: dict) -> dict:
    return {"id": p["id"], "caption": p["title"], "description": p["title"], "permalink": f"https://www.instagram.com/reel/{p['id']}/",
            "permalink_url": f"/reel/{p['id']}/", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(p["at"])),
            "status": {"video_status": "ready", "publishing_phase": {"status": "complete"}}}


async def meta(request: Request, path: str) -> Response:
    if path.endswith("dialog/oauth"):
        return sign_in(request, "meta", "Meta")
    path = re.sub(r"^v[\d.]+/", "", path)
    form = {**request.query_params, **(dict(await request.form()) if request.method == "POST" and "form" in request.headers.get("content-type", "") else {})}
    if path == "oauth/access_token":
        login = (w.live.get(form["fb_exchange_token"]) or (0, None))[1] if "fb_exchange_token" in form else _use_code(form, "meta")
        return JSONResponse({"access_token": w.token("user", "meta", login)}) if login else _meta_error(100, "Invalid code")
    if path == "debug_token":
        login = (w.live.get(form["input_token"]) or (0, None))[1]
        ends = w.meta_ends.get(login, int(time.time()) + 90 * 86400)
        return JSONResponse({"data": {"is_valid": bool(login) and login not in w.revoked and ends > time.time(),
                                      "expires_at": 0, "data_access_expires_at": ends}})
    login = _login(request, "meta")
    if not login:
        return _meta_error(190, "Error validating access token", 401)
    page, ig = f"page-{login}", f"ig-{login}"
    if path == "me/permissions":
        every = ("pages_show_list,pages_read_engagement,pages_manage_posts,instagram_basic,instagram_content_publish,"
                 "business_management,read_insights,instagram_manage_insights")
        return JSONResponse({"data": [{"permission": p, "status": "granted"} for p in w.scopes.get(login, every).split(",")]})
    if path == "me/accounts":
        return JSONResponse({"data": [] if login == "nobody" else [{
            "id": page, "name": f"{login} Page", "access_token": w.token("page", "meta", login),
            "instagram_business_account": {"id": ig, "username": login}}]})
    if path == page:
        return JSONResponse({"id": page, "name": f"{login} Page"})
    if path == ig:
        return JSONResponse({"id": ig, "username": login})

    if path == f"{ig}/media" and request.method == "POST":
        if r := _refused("instagram.start"):
            return r
        cid = w.new("container")
        w.sessions[cid] = {"login": login, "title": form["caption"], "data": b""}
        return _step("instagram.start", JSONResponse({"id": cid}))
    if path == f"{ig}/media":
        return JSONResponse({"data": [_reel(p) for p in reversed(w.posts) if p["account"] == ig]})
    if path == f"{ig}/media_publish":
        if r := _refused("instagram.publish"):
            return r
        up = w.sessions[form["creation_id"]]
        if not up["data"] or up.get("post"):
            return _meta_error(9007 if not up["data"] else 9004, "The media is not ready or was already published")
        up["post"] = _publish("instagram", login, ig, up["title"], "public", up["data"])
        return _step("instagram.publish", JSONResponse({"id": up["post"]["id"]}))
    if path == f"{page}/video_reels" and request.method == "GET":
        return JSONResponse({"data": [_reel(p) for p in reversed(w.posts) if p["account"] == page]})
    if path == f"{page}/video_reels":
        if form["upload_phase"] == "start":
            if r := _refused("facebook.start"):
                return r
            vid = w.new("fbvideo")
            w.sessions[vid] = {"login": login, "data": b""}
            return _step("facebook.start", JSONResponse({"video_id": vid, "upload_url": f"https://rupload.facebook.com/video-upload/{vid}"}))
        up = w.sessions[form["video_id"]]
        if not up["data"]:
            return _meta_error(100, "No video")
        if "post" not in up:
            up["post"] = _publish("facebook", login, page, form.get("description", ""), "public", up["data"])
            up["post"]["id"] = form["video_id"]
        return _step("facebook.publish", JSONResponse({"success": True}))
    if path.endswith(("/insights", "/video_insights")):
        n = w.numbers.get(path.split("/")[0], {})
        return JSONResponse({"data": [{"name": k, "values": [{"value": v}]} for k, v in n.items() if k in form["metric"].split(",")]})
    if found := next((p for p in w.posts if p["id"] == path), None):
        return JSONResponse(_reel(found))
    if path in w.sessions:
        up = w.sessions[path]
        if path.startswith("container"):
            return JSONResponse({"id": path, "status_code": "PUBLISHED" if up.get("post") else "FINISHED" if up["data"] else "IN_PROGRESS"})
        return JSONResponse({"id": path, "status": {"video_status": "upload_complete" if up["data"] else "processing",
                                                         "publishing_phase": {"status": "not_started"}}})
    return _meta_error(100, "Unsupported get request")


async def rupload(request: Request, path: str) -> Response:
    if not _login(request, "meta"):
        return _meta_error(190, "Error validating access token", 401)
    up, data = w.sessions[path.rpartition("/")[2]], await request.body()
    if len(data) != int(request.headers["file_size"]):
        return _meta_error(100, "PartialRequestError")
    up["data"] = data
    return _step("meta.bytes", JSONResponse({"success": True}))


# ---------------------------------------------------------------- TikTok
def _tiktok(data: dict | None = None, code: str = "ok", status: int = 200) -> Response:
    return JSONResponse({"data": data or {}, "error": {"code": code, "message": "" if code == "ok" else code, "log_id": "1"}}, status)


async def tiktok(request: Request, path: str) -> Response:
    if path == "v2/auth/authorize/":
        return sign_in(request, "tiktok", "TikTok")
    if path == "v2/oauth/revoke/":
        w.given_back.append((await request.form())["token"])
        return JSONResponse({})
    if path == "v2/oauth/token/":
        form = dict(await request.form())
        if form["grant_type"] == "refresh_token":
            login = (w.live.pop(form["refresh_token"], None) or (0, None))[1]  # each refresh token works once
        else:
            login = _use_code(form, "tiktok")
        if not login or login in w.revoked:
            return JSONResponse({"error": "invalid_grant", "error_description": "", "log_id": "1"}, 400)
        return JSONResponse({"access_token": w.token("access", "tiktok", login), "expires_in": 86400, "open_id": f"tt-{login}",
                             "refresh_token": w.token("refresh", "tiktok", login), "refresh_expires_in": 31536000,
                             "scope": w.scopes.get(login, "user.info.basic,video.publish,video.list"), "token_type": "Bearer"})
    if path.startswith("upload/"):
        up, data = w.sessions[path.removeprefix("upload/")], await request.body()
        first, last, total = map(int, re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", request.headers["content-range"]).groups())
        if first != len(up["data"]) or len(data) != last - first + 1:
            return Response(status_code=416)
        up["data"] += data
        if len(up["data"]) >= total and "post" not in up:
            up["post"] = _publish("tiktok", up["login"], f"tt-{up['login']}", up["info"]["title"], up["info"]["privacy_level"], up["data"])
            return _step("tiktok.publish", Response(status_code=201))
        return Response(status_code=206)
    login = _login(request, "tiktok")
    if not login:
        return _tiktok(code="access_token_invalid", status=401)
    if path == "v2/user/info/":
        return _tiktok({"user": {"open_id": f"tt-{login}", "display_name": f"{login} on TikTok"}})
    if path == "v2/post/publish/creator_info/query/":
        return _tiktok({"creator_nickname": login, "privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"],
                        "comment_disabled": False, "duet_disabled": False, "stitch_disabled": False, "max_video_post_duration_sec": 600})
    if path == "v2/post/publish/video/init/":
        if r := _refused("tiktok.start"):
            return r
        body = await request.json()
        pid = w.new("v_pub")
        w.sessions[pid] = {"login": login, "info": body["post_info"], "data": b""}
        return _step("tiktok.start", _tiktok({"publish_id": pid, "upload_url": f"https://open-upload.tiktokapis.com/upload/{pid}"}))
    if path == "v2/post/publish/status/fetch/":
        up = w.sessions.get((await request.json())["publish_id"])
        if up is None:
            return _tiktok(code="invalid_publish_id", status=400)
        if "post" not in up:
            return _tiktok({"status": "PROCESSING_UPLOAD"})
        public = up["post"]["visibility"] == "PUBLIC_TO_EVERYONE"
        return _tiktok({"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [up["post"]["id"]] if public else []})
    if path == "v2/video/query/":
        ids = (await request.json())["filters"]["video_ids"]
        return _tiktok({"videos": [{"id": p["id"], "share_url": f"https://www.tiktok.com/@{login}/video/{p['id']}", **w.numbers.get(p["id"], {})}
                                   for p in w.posts if p["id"] in ids and p["login"] == login]})
    return _tiktok(code="invalid_params", status=400)


# ---------------------------------------------------------------- Razorpay
RAZORPAY = {"RAZORPAY_KEY_ID": "rzp_test_standin", "RAZORPAY_KEY_SECRET": "r-secret", "RAZORPAY_WEBHOOK_SECRET": "r-hook"}
MONTH_S = 30 * 24 * 3600


def _entity(x: dict) -> dict:
    return {k: v for k, v in x.items() if not k.startswith("_")}


def tell_shop(event: str, sub: dict, times: int = 1) -> None:
    """A signed message to ClipForge, when it listens."""
    if not w.shop:
        return
    body = json.dumps({"entity": "event", "event": event, "contains": ["subscription"], "payload": {"subscription": {"entity": _entity(sub)}}}).encode()
    headers = {"X-Razorpay-Signature": hmac.new(b"r-hook", body, hashlib.sha256).hexdigest(), "x-razorpay-event-id": w.new("evt_"),
               "Content-Type": "application/json"}

    def send() -> None:
        for _ in range(times):
            try:
                httpx.post(f"{w.shop}/api/v1/webhooks/razorpay", content=body, headers=headers, timeout=5)
            except httpx.HTTPError:
                pass
    threading.Thread(target=send, daemon=True).start()


def _invoice(sub: dict, amount: int) -> None:
    now = int(time.time())
    w.invoices.append({"id": w.new("inv_"), "subscription_id": sub["id"], "payment_id": w.new("pay_"), "status": "paid", "amount": amount,
                       "amount_paid": amount, "paid_at": now, "currency": "INR"})


def charge(sub_id: str, works: bool = True) -> None:
    """The monthly payment, or the first one."""
    with w.lock:
        sub, now = w.subs[sub_id], int(time.time())
        if works:
            _invoice(sub, w.plans[sub["plan_id"]]["item"]["amount"])
            sub |= {"status": "active", "current_start": now, "current_end": now + MONTH_S, "paid_count": sub["paid_count"] + 1}
        else:
            sub["status"] = "pending"
    tell_shop("subscription.charged" if works else "subscription.pending", sub)


def pay(sub_id: str) -> None:
    """The customer confirms on the payment page."""
    with w.lock:
        sub = w.subs[sub_id]
        if sub["status"] in ("pending", "halted"):
            return charge(sub_id)
        if sub["status"] != "created":
            return None
        for addon in sub["_addons"]:
            _invoice(sub, addon["item"]["amount"])
        if not sub["start_at"]:
            return charge(sub_id)
        sub["status"] = "authenticated"
    return tell_shop("subscription.authenticated", sub)


def end(sub_id: str, status: str = "cancelled") -> None:
    with w.lock:
        w.subs[sub_id] |= {"status": status, "ended_at": int(time.time())}
    tell_shop(f"subscription.{status}", w.subs[sub_id])


def _razorpay_error(words: str) -> Response:
    return JSONResponse({"error": {"code": "BAD_REQUEST_ERROR", "description": words}}, 400)


async def razorpay(request: Request, path: str) -> Response:
    sent = base64.b64decode(request.headers.get("authorization", "").removeprefix("Basic ") or b"").decode()
    if sent != "rzp_test_standin:r-secret":
        return JSONResponse({"error": {"code": "BAD_REQUEST_ERROR", "description": "Authentication failed"}}, 401)
    path = path.removeprefix("v1/")
    if refused := _refused(f"{request.method} {path.partition('/')[0]}"):
        return refused
    body = await request.json() if request.method == "POST" else {}
    if path == "plans":
        x = {"id": w.new("plan_"), "entity": "plan", **body}
        w.plans[x["id"]] = x
        return JSONResponse(x)
    if path == "invoices":
        q = request.query_params
        mine = [x for x in w.invoices if x["subscription_id"] == q["subscription_id"]][::-1]
        skip = int(q.get("skip", 0))
        return JSONResponse({"entity": "collection", "items": mine[skip:skip + int(q.get("count", 10))]})
    if path == "subscriptions":
        if extra := set(body) - {"plan_id", "total_count", "quantity", "start_at", "expire_by", "customer_notify", "addons", "notes"}:
            return _razorpay_error(f"{extra} is/are not required and should not be sent")
        if body["plan_id"] not in w.plans or body.get("start_at", time.time() + 9) < time.time():
            return _razorpay_error("The plan doesn't exist, or the start is in the past")
        sid = w.new("sub_")
        w.subs[sid] = {"id": sid, "entity": "subscription", "plan_id": body["plan_id"], "status": "created", "current_start": None, "current_end": None,
                       "start_at": body.get("start_at"), "paid_count": 0, "short_url": f"{w.here}/rzp.io/{sid}", "_addons": body.get("addons", [])}
        return _step("subscribe", JSONResponse(_entity(w.subs[sid])))
    _, sid, *action = path.split("/")
    sub = w.subs.get(sid)
    if sub is None:
        return _razorpay_error("The id provided does not exist")
    if action == ["cancel"]:
        if sub["status"] in ("cancelled", "completed", "expired"):
            return _razorpay_error("Subscription is not cancellable in cancelled status.")
        if body["cancel_at_cycle_end"]:
            if sub["status"] != "active":
                return _razorpay_error("Subscription cannot be cancelled since no billing cycle is going on")
            sub["_cancel_at_end"] = True
        else:
            end(sid)
        return _step("cancel", JSONResponse(_entity(sub)))
    return JSONResponse(_entity(sub))


async def pay_page(request: Request, path: str) -> Response:
    sub = w.subs.get(path)
    if sub is None:
        return HTMLResponse("gone", 404)
    if request.query_params.get("do") == "pay":
        pay(path)
    elif request.query_params.get("do") == "fail" and sub["status"] == "active":
        charge(path, works=False)
    amount = sum(a["item"]["amount"] for a in sub["_addons"]) or (0 if sub["start_at"] else w.plans[sub["plan_id"]]["item"]["amount"])
    todo = sub["status"] in ("created", "pending", "halted")
    return HTMLResponse(f"""<!DOCTYPE html><html lang="en"><title>Razorpay (stand-in)</title>
        <h1>Razorpay stand-in</h1><p>This is not Razorpay. It is a part of ClipForge's tests, and no money moves.</p>
        <p>{html.escape(w.plans[sub['plan_id']]['item']['name'])}: <b>{amount / 100:.2f} rupees now</b>. Status: {sub['status']}</p>
        {'<form><button name="do" value="pay">Pay</button></form>' if todo else '<p>Done. You can close this page.</p>'}</html>""")


# ---------------------------------------------------------------- one server for all
HOSTS = {"accounts.google.com": google, "oauth2.googleapis.com": google, "www.googleapis.com": google, "youtubeanalytics.googleapis.com": google,
         "docs.google.com": picker,
         "www.facebook.com": meta, "graph.facebook.com": meta, "rupload.facebook.com": rupload,
         "www.tiktok.com": tiktok, "open.tiktokapis.com": tiktok, "open-upload.tiktokapis.com": tiktok,
         "api.razorpay.com": razorpay, "rzp.io": pay_page}


async def every(request: Request) -> Response:
    host, _, path = request.path_params["rest"].partition("/")
    if host == "control":  # for the browser tests
        if path == "drive":  # a file in this person's Drive
            q = request.query_params
            return JSONResponse(add_to_drive(q["login"], q["name"], await request.body()))
        if path == "charge":  # what Razorpay does by itself after a month
            q = request.query_params
            charge(q["sub"], works=q.get("works", "1") == "1")
            return JSONResponse({})
        if path == "subscriptions":
            return JSONResponse([_entity(x) for x in w.subs.values()])
        if path == "posts":
            return JSONResponse(w.posts)
        if path == "numbers":  # what this post has reached
            w.numbers[request.query_params["post"]] = await request.json()
            return JSONResponse({})
        if path == "lose":  # the next answer of this step
            w.lose_answer.add(request.query_params["step"])
            return Response(status_code=204)
        {"revoke": w.revoked.add}[path](request.query_params["login"])
        return Response(status_code=204)
    if host == "apis.google.com":
        return picker_script(request)
    if host in w.down or host not in HOSTS:
        return Response("down", 503)
    with w.lock:
        return await HOSTS[host](request, path)


app = Starlette(routes=[Route("/{rest:path}", every, methods=["GET", "POST", "PUT"])])


def serve(port: int) -> uvicorn.Server:
    """In a thread of this process."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    threading.Thread(target=server.run, daemon=True).start()
    w.here = f"http://localhost:{port}"
    while not server.started:
        time.sleep(0.02)
    return server


SETTINGS = {"GOOGLE_CLIENT_ID": "123456-id", "GOOGLE_PICKER_KEY": "g-key", "GOOGLE_CLIENT_SECRET": "g-secret", "META_APP_ID": "m-id", "META_APP_SECRET": "m-secret",
            "TIKTOK_CLIENT_KEY": "t-key", "TIKTOK_CLIENT_SECRET": "t-secret"}
# Who sells, on the stand-in's invoices. This GSTIN is made up
SELLER = {"SELLER_NAME": "ClipForge (test)", "SELLER_ADDRESS": "1 Test Street\nBengaluru 560001", "SELLER_EMAIL": "billing@clipforge.test"}
