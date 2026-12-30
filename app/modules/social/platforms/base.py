"""What all platforms have in common: fixed addresses, and three kinds of failure."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)


class PlatformError(Exception):
    """The message is for people, and holds no secret."""


class NeedsReconnect(PlatformError):
    """The permission is gone. Only a person can give it again."""


class Unavailable(PlatformError):
    """Not now: the platform is down, too busy, or this server's own setup is wrong. Trying later can help."""


class Refused(PlatformError):
    """The platform says no to this very request. The same again would be refused again."""


@dataclass
class Tokens:
    """Stored encrypted, as a whole."""
    access: str
    refresh: str | None = None
    access_until: str | None = None  # ISO time
    page_id: str | None = None

    def fresh(self) -> bool:
        return self.access_until is None or datetime.fromisoformat(self.access_until) > datetime.now(UTC) + timedelta(minutes=5)


@dataclass
class Found:
    """An account that the person who signed in may use."""
    platform: str
    external_id: str
    name: str
    tokens: Tokens = field(repr=False)
    expires_at: str | None = None  # ISO time


@dataclass
class Health:
    name: str
    expires_at: datetime | None = None


def until(seconds: Any) -> str | None:
    return (datetime.now(UTC) + timedelta(seconds=int(seconds))).isoformat() if seconds else None


def when(iso: str | None) -> datetime | None:
    return datetime.fromisoformat(iso) if iso else None


def address(url: str) -> str:
    """The platform's address, or its double while testing."""
    double = get_settings().platforms_test_url
    if not double:
        return url
    if urlsplit(double).hostname not in ("localhost", "127.0.0.1"):
        raise RuntimeError("PLATFORMS_TEST_URL is only for tests on this computer")
    return f"{double.rstrip('/')}/{url.removeprefix('https://')}"


def client(timeout: float = 20) -> httpx.Client:
    return httpx.Client(timeout=timeout, follow_redirects=False)


def withdraw(url: str, name: str, **form: str) -> None:
    """Give a permission back. A platform that doesn't know it any more is fine."""
    status, d = ask("POST", url, name, data=form)
    if status >= 400:
        log.info("%s did not withdraw a permission: %s %s", name, status, d.get("error"))


def ask(method: str, url: str, name: str, **kw: Any) -> tuple[int, dict]:
    """(status, JSON). Only for requests that may safely be repeated."""
    try:
        with client() as c:
            r = c.request(method, address(url), **kw)
        if r.status_code >= 500 or r.status_code == 429:
            raise Unavailable(f"{name} is not available right now.")
        body = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as e:
        raise Unavailable(f"{name} could not be reached.") from e
    return r.status_code, body if isinstance(body, dict) else {}
