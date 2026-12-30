"""How many requests one browser and one network may send, so that a script gone wild doesn't slow everybody down.

Counted in this process's memory, because asking the database about every request would cost more than most requests do.
With several API processes the limits are per process. Sign-in, codes and emails have stricter limits of their own
(rate_limit.py), which are shared and survive a restart.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.rate_limit import network
from app.core.web_app import session_cookie
from app.utils.request_context import error_body


@dataclass(frozen=True)
class Allowance:
    a_second: float
    at_once: int


# A page asks for up to ten things at once and then a few every 2.5 seconds. An office shares one network
BROWSER, NETWORK = Allowance(20, 200), Allowance(100, 1000)
MOST_KEPT = 20_000


class Traffic:
    def __init__(self, app: ASGIApp, browser: Allowance = BROWSER, whole_network: Allowance = NETWORK):
        self.app, self.browser, self.network = app, browser, whole_network
        self.left: dict[str, tuple[float, float]] = {}  # who: (requests left, when that was)

    def _take(self, who: str, allowed: Allowance, now: float) -> float:
        """Seconds to wait. 0: go on."""
        left, since = self.left.get(who, (allowed.at_once, now))
        left = min(allowed.at_once, left + (now - since) * allowed.a_second)
        go = left >= 1
        self.left[who] = (left - 1 if go else left, now)
        return 0 if go else (1 - left) / allowed.a_second

    def _forget(self, now: float) -> None:
        """Whoever has been quiet for a while has their full allowance back anyway."""
        quiet = max(a.at_once / a.a_second for a in (self.browser, self.network))
        self.left = {k: v for k, v in self.left.items() if now - v[1] < quiet}
        if len(self.left) > MOST_KEPT:  # an attack with made-up cookies. The networks still count
            self.left = {k: v for k, v in self.left.items() if k.startswith("n:")}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith(("/api/", "/health")):
            now, request = time.monotonic(), Request(scope)
            if len(self.left) > MOST_KEPT:
                self._forget(now)
            wait = self._take(f"n:{network(request.client.host if request.client else None)}", self.network, now)
            if not wait and (cookie := request.cookies.get(session_cookie())):
                wait = self._take(f"b:{hashlib.sha256(cookie.encode()).hexdigest()[:32]}", self.browser, now)
            if wait:
                await JSONResponse(error_body("rate_limited", "Too many requests. Please wait a moment."), status_code=429,
                                   headers={"Retry-After": str(int(wait) + 1)})(scope, receive, send)
                return
        await self.app(scope, receive, send)
