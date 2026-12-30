"""Who is asking? Used by every route that needs a signed-in person."""
from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, Request, Response

from app.core.errors import ApiError
from app.core.http_security import SAFE_METHODS
from app.core.web_app import https, session_cookie
from app.modules.identity import service


def set_cookie(response: Response, token: str) -> None:
    response.set_cookie(session_cookie(), token, max_age=int(service.SESSION_MAX.total_seconds()), path="/", secure=https(),
                        httponly=True, samesite="lax")


def clear_cookie(response: Response) -> None:
    response.delete_cookie(session_cookie(), path="/", secure=https(), httponly=True, samesite="lax")


def visitor(request: Request) -> service.Visitor:
    # uvicorn fills in the real address from the proxy listed in FORWARDED_ALLOW_IPS
    return service.Visitor(request.client.host if request.client else None, request.headers.get("user-agent"))


def signed_in(request: Request) -> service.Identity:
    token = request.cookies.get(session_cookie(), "")
    who = service.identify(token) if token else None
    if who is None:
        raise ApiError(401, "not_signed_in", "Please sign in.")
    if request.method not in SAFE_METHODS and not hmac.compare_digest(
            request.headers.get("x-csrf-token", "").encode(), service.csrf_token(token).encode()):
        raise ApiError(403, "csrf", "This page is out of date. Reload it and try again.")
    return who


SignedInUser = Annotated[service.Identity, Depends(signed_in)]
From = Annotated[service.Visitor, Depends(visitor)]
