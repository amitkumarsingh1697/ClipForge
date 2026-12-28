"""Host and Origin checks, and headers, for the hosted edition's API."""
from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings
from app.utils.request_context import error_body

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
MAX_BODY = 3 * 1024 * 1024  # a logo is the largest thing sent here; videos go straight to storage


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

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h["Cache-Control"] = "no-store"
                h["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                h["X-Content-Type-Options"] = "nosniff"
                h["Referrer-Policy"] = "no-referrer"
                h["Cross-Origin-Resource-Policy"] = "same-origin"
                if self.https:
                    h["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        headers = Headers(scope=scope)
        refused = None
        if scope["path"] != "/health":  # load balancers ask by address
            if headers.get("host", "").lower() != self.host:
                refused = 400, "bad_request", "This address isn't served here."
            elif scope["method"] not in SAFE_METHODS and headers.get("origin", "").lower() != self.origin:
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
