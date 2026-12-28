"""Password hashing and the rules for a new password."""
from __future__ import annotations

import hashlib
import logging
import threading

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import get_settings
from app.core.errors import ApiError

log = logging.getLogger(__name__)

MIN_LENGTH, MAX_LENGTH = 12, 200
_hasher = PasswordHasher(time_cost=2, memory_cost=46 * 1024, parallelism=1)
# Each hash takes 46 MB. Without a limit, a burst of sign-ins could use up the server's memory.
_slots = threading.BoundedSemaphore(4)
_NOBODY = _hasher.hash("no account has this password")


def hash_password(password: str) -> str:
    with _slots:
        return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Takes the same time when there is no account, so the answer's speed doesn't reveal which emails exist."""
    with _slots:
        try:
            return _hasher.verify(stored or _NOBODY, password) and stored is not None
        except (VerificationError, InvalidHashError):
            return False


def needs_rehash(stored: str) -> bool:
    return _hasher.check_needs_rehash(stored)


def _leaked(password: str) -> bool:
    if not get_settings().password_breach_check:
        return False
    digest = hashlib.sha1(password.encode(), usedforsecurity=False).hexdigest().upper()
    try:
        r = httpx.get(f"https://api.pwnedpasswords.com/range/{digest[:5]}", headers={"Add-Padding": "true"}, timeout=3)
        r.raise_for_status()
    except httpx.HTTPError as e:  # their outage must not stop people from signing up
        log.warning("password leak check skipped: %s", type(e).__name__)
        return False
    rows = (line.partition(":") for line in r.text.splitlines())
    return any(suffix == digest[5:] and count.strip() != "0" for suffix, _, count in rows)  # padding has count 0


def check_new_password(password: str, email: str) -> None:
    problem = None
    if len(password) < MIN_LENGTH:
        problem = f"Use at least {MIN_LENGTH} characters."
    elif len(password) > MAX_LENGTH:
        problem = f"Use at most {MAX_LENGTH} characters."
    elif len(set(password)) < 5 or password.lower() in (email.lower(), email.lower().split("@")[0]):
        problem = "This password is too easy to guess."
    elif _leaked(password):
        problem = "This password has appeared in a data leak. Choose another one."
    if problem:
        raise ApiError(422, "weak_password", problem, fields={"password": problem})
