"""Request checks and response headers for the web app.

The app trusts requests from this computer when no API_TOKEN is set, and a web
page open in the same browser also sends its requests from this computer. So:

  * Host must be a name this app is meant to have. A page that points its own
    domain at 127.0.0.1 (DNS rebinding) still sends its own domain as Host.
    IP addresses are accepted, because rebinding needs a domain name.
  * A request that another site caused is refused, using the Origin and
    Sec-Fetch-Site headers that browsers add and pages cannot change. Programs
    such as curl or Telegram send neither and are not affected.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import re
import socket
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Pages another site may link to. Google sends the browser back to the callback; its `state` is checked there.
LINKABLE = {"/", "/health", "/auth/youtube/callback"}
DEFAULT_PORTS = {"http": 80, "https": 443}
UI_FILE = Path(__file__).resolve().parents[1] / "static" / "index.html"


def _split(netloc: str) -> tuple[str, int | None] | None:
    """(host, port) of a Host header or URL authority, or None when it is malformed."""
    if not netloc or re.search(r"[\s/@\\?#]", netloc):
        return None
    try:
        p = urlsplit(f"//{netloc}")
        return ((p.hostname or "").rstrip("."), p.port) if p.hostname else None
    except ValueError:
        return None


@lru_cache
def _own_names() -> frozenset[str]:
    """This computer's own name, so a phone can use http://my-mac.local:8000."""
    name = socket.gethostname().lower().rstrip(".")
    short = name.split(".")[0]
    return frozenset({name, short, f"{short}.local"} - {""})


def host_allowed(header: str) -> bool:
    parts = _split(header)
    if not parts:
        return False
    host = parts[0]
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    extra = {h.strip().lower() for h in get_settings().allowed_hosts.split(",") if h.strip()}
    return host == "localhost" or host in _own_names() or host in extra


def _same_origin(origin: str, host: str) -> bool:
    """The scheme is not compared: behind an HTTPS proxy the app itself sees http."""
    try:
        o = urlsplit(origin)
    except ValueError:
        return False
    if o.scheme not in DEFAULT_PORTS:
        return False
    a, b = _split(o.netloc), _split(host)
    if not a or not b:
        return False
    default = DEFAULT_PORTS[o.scheme]
    return a[0] == b[0] and (a[1] or default) == (b[1] or default)


def refusal(method: str, path: str, headers: Headers) -> tuple[int, str] | None:
    """(status, reason) when the request must be refused."""
    host = headers.get("host", "")
    if not host_allowed(host):
        return 400, "This address isn't allowed. Add its host name to ALLOWED_HOSTS in .env and restart ClipForge."
    if method in SAFE_METHODS and path in LINKABLE:
        return None
    origin = headers.get("origin")
    if origin is not None and not _same_origin(origin, host):
        return 403, "Refused: this request came from another website."
    if headers.get("sec-fetch-site", "none").lower() not in ("same-origin", "none"):
        return 403, "Refused: this request came from another website."
    return None


@lru_cache
def _script_hashes(mtime_ns: int) -> str:
    """The page's own inline scripts are allowed by hash, so an injected script does not run."""
    html = UI_FILE.read_bytes()
    scripts = re.findall(rb"<script>(.*?)</script>", html, re.S)
    return " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(s).digest()).decode()}'" for s in scripts) or "'none'"


def content_security_policy() -> str:
    return "; ".join((
        "default-src 'none'",
        f"script-src {_script_hashes(UI_FILE.stat().st_mtime_ns)}",
        "style-src 'unsafe-inline'",  # the page sets widths and colours with style attributes
        "img-src 'self' data:",
        "media-src 'self'",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ))


class WebSecurity:
    """Plain ASGI middleware, so uploads and videos keep streaming."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h["Content-Security-Policy"] = content_security_policy()
                h["X-Content-Type-Options"] = "nosniff"
                h["X-Frame-Options"] = "DENY"
                h["Referrer-Policy"] = "same-origin"
                h["Cross-Origin-Resource-Policy"] = "same-origin"
            await send(message)

        refused = refusal(scope["method"], scope["path"], Headers(scope=scope))
        if refused:
            await JSONResponse({"detail": refused[1]}, status_code=refused[0])(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)
