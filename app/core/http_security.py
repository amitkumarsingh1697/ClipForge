"""Host and Origin checks, and headers, for the hosted edition: its API and its pages."""
from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings
from app.core import storage
from app.utils.request_context import error_body

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
MAX_BODY = 3 * 1024 * 1024  # a logo is the largest thing sent here; videos go straight to storage


HEALTH = ("/health", "/health/work")
WEBHOOKS = "/api/v1/webhooks/"  # from servers and not from pages. Their signature is checked instead
API_POLICY = "default-src 'none'; frame-ancestors 'none'"


def page_policy() -> str:
    """The pages run only our own scripts and styles. Videos and covers come from the storage, and uploads go there."""
    files = f" {origin}" if (origin := storage.origin()) else ""
    return ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; manifest-src 'self'; "
            f"img-src 'self' data: blob:{files}; media-src 'self'{files}; connect-src 'self'{files}; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def drive_policy(policy: str) -> str:
    """One page, /drive, opens Google's window for picking files. It needs Google's script, frame and styles, which no
    other page gets."""
    google, frames = "https://apis.google.com https://www.gstatic.com https://ssl.gstatic.com", "https://docs.google.com https://drive.google.com"
    if double := get_settings().platforms_test_url:
        google = frames = double.rstrip("/")
    return (policy.replace("script-src 'self'", f"script-src 'self' {google}")
            .replace("style-src 'self'", f"style-src 'self' 'unsafe-inline' {google}")
            .replace("img-src 'self'", f"img-src 'self' {google}")
            .replace("connect-src 'self'", f"connect-src 'self' {google}") + f"; frame-src {frames}")


class ApiSecurity:
    """Only the public address is served, and only its own pages may change anything. The per-session CSRF token is a
    second check (app/modules/identity/deps.py); this one also covers sign-in, where there is no session yet."""

    def __init__(self, app: ASGIApp):
        self.app = app
        url = urlsplit(get_settings().public_url)
        local = url.hostname in ("localhost", "127.0.0.1")
        if not url.hostname or url.scheme != "https" and not (local and url.scheme == "http"):
            raise RuntimeError("PUBLIC_URL must be the https:// address people open (http:// only for localhost)")
        self.host, self.origin = url.netloc.lower(), f"{url.scheme}://{url.netloc}".lower()
        self.https = url.scheme == "https"
        self.page_policy = page_policy()
        self.drive_policy = drive_policy(self.page_policy)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        api = scope["path"].startswith("/api/") or scope["path"] in HEALTH
        drive = scope["path"] == "/drive"

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                if api or "cache-control" not in h:
                    h["Cache-Control"] = "no-store"
                h["Content-Security-Policy"] = API_POLICY if api else self.drive_policy if drive else self.page_policy
                h["X-Content-Type-Options"] = "nosniff"
                # Google checks that its key is used on our address. It learns that address and nothing more
                h["Referrer-Policy"] = "strict-origin" if drive else "no-referrer"
                h["Cross-Origin-Resource-Policy"] = "same-origin"
                h["Cross-Origin-Opener-Policy"] = "same-origin"
                h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                if self.https:
                    h["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        headers = Headers(scope=scope)
        refused = None
        if scope["path"] not in HEALTH:  # load balancers ask by address
            if headers.get("host", "").lower() != self.host:
                refused = 400, "bad_request", "This address isn't served here."
            elif scope["method"] not in SAFE_METHODS and not scope["path"].startswith(WEBHOOKS) and headers.get("origin", "").lower() != self.origin:
                refused = 403, "forbidden", "Refused: this request did not come from ClipForge's own pages."
            elif "transfer-encoding" in headers:  # browsers always say how much they send
                refused = 411, "bad_request", "The length of the request is missing."
            elif int(headers.get("content-length") or 0) > MAX_BODY:
                refused = 413, "too_large", "This is too large."
        if refused:
            status, code, message = refused
            await JSONResponse(error_body(code, message), status_code=status)(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)
