"""For the people who run ClipForge. Everything comes from database functions that check the session themselves and
return numbers and accounts: no videos, clips, comments, client names or messages."""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import time
import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import ProgrammingError

from app.core import crypto, rate_limit
from app.core.db import global_session
from app.core.errors import ApiError
from app.modules.identity.service import Identity as Who
from app.modules.platform.models import AdminKey

log = logging.getLogger(__name__)
PAGE, STEP_S = 50, 30


def context(user_id: uuid.UUID) -> str:
    return f"admin-key|{user_id}"


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code(secret: str, step: int) -> str:
    """RFC 6238, as every authenticator app does it."""
    digest = hmac.digest(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1)
    at = digest[-1] & 15
    return f"{(int.from_bytes(digest[at:at + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06}"


def open_area(who: Who, given: str) -> None:
    rate_limit.hit("admin-code", str(who.user.id), 5, 15 * 60)
    with global_session() as s:
        key = s.get(AdminKey, who.user.id)
        if key is not None:
            secret = crypto.unseal(crypto.Sealed(key.ciphertext, key.wrapped_key, key.kek_id), context(who.user.id))
            now = int(time.time()) // STEP_S
            for step in (now, now - 1, now + 1):  # clocks are never quite the same
                if hmac.compare_digest(code(secret, step).encode(), given.encode()):
                    if s.scalar(text("SELECT admin_open(:s, :n)"), {"s": who.session_id, "n": step}):
                        rate_limit.clear("admin-code", str(who.user.id))
                        log.warning("administrator %s opened the admin area", who.user.id)
                        return
                    break
    raise ApiError(422, "wrong_code", "This code is not right, or it was used before. Wait for the next one.")


def ask(who: Who, function: str, **args: Any) -> Any:
    """Calls admin_<function>. The database refuses when the area is not open in this session."""
    names = "".join(f", :{a}" for a in args)
    try:
        with global_session() as s:
            return s.scalar(text(f"SELECT admin_{function}(:session{names})"), {"session": who.session_id, **args})
    except ProgrammingError as e:
        if getattr(e.orig, "sqlstate", None) == "42501":
            raise ApiError(403, "code_needed", "Enter a code from your authenticator app.") from None
        raise


def page(who: Who, function: str, number: int, **args: Any) -> dict:
    rows = ask(who, function, **args, skip=number * PAGE)
    return {"items": rows[:PAGE], "more": len(rows) > PAGE}


def rotate() -> int:
    """Moves the keys of the administrators to the newest master key."""
    current, moved = crypto.current_key_id(), 0
    with global_session() as s:
        for k in s.scalars(select(AdminKey).where(AdminKey.kek_id != current)):
            sealed = crypto.rewrap(crypto.Sealed(k.ciphertext, k.wrapped_key, k.kek_id), context(k.user_id))
            k.wrapped_key, k.kek_id = sealed.wrapped_key, sealed.kek_id
            moved += 1
    return moved
