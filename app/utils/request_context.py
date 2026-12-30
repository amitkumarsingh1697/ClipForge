"""Gives every request an id, and answers unexpected errors without showing their insides."""
from __future__ import annotations

import logging
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.utils.logs import request_id

log = logging.getLogger(__name__)
SLOW_S = 2.0


def error_body(code: str, message, **extra) -> dict:
    """`detail` is what the web page reads; `error` is the shape from docs/API_DESIGN.md."""
    text = message if isinstance(message, str) else "Some of the values are not valid."
    return {"detail": message, "error": {"code": code, "message": text, "request_id": request_id.get(), **extra}}


class RequestContext:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = uuid.uuid4().hex[:12]
        reset = request_id.set(rid)
        started, since = False, time.monotonic()

        async def send_with_id(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                if (took := time.monotonic() - since) > SLOW_S:  # until the answer began: sending a video may take long
                    log.warning("slow: %s %s took %.1f s, answer %d", scope["method"], scope["path"], took, message["status"])
                MutableHeaders(scope=message)["X-Request-ID"] = rid
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            log.exception("unhandled error in %s %s", scope["method"], scope["path"])
            if started:  # half of the answer is already out: all we can do is cut it off
                raise
            body = error_body("internal_error", f"Something went wrong inside ClipForge (reference {rid}).")
            await JSONResponse(body, status_code=500)(scope, receive, send_with_id)
        finally:
            request_id.reset(reset)
