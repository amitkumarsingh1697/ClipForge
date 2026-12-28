"""Attempt counters in PostgreSQL, shared by all web processes.

Sign-in traffic is small, so this needs no Redis, and a counter can't be lost by a cache restart.
"""
from __future__ import annotations

import hashlib
import ipaddress
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import global_session
from app.core.errors import ApiError
from app.core.models import Base


class RateLimit(Base):
    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(primary_key=True)
    count: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(index=True)


_HIT = text("""
    INSERT INTO rate_limits AS r (key, count, expires_at) VALUES (:key, 1, now() + make_interval(secs => :window))
    ON CONFLICT (key) DO UPDATE SET
        count = CASE WHEN r.expires_at <= now() THEN 1 ELSE r.count + 1 END,
        expires_at = CASE WHEN r.expires_at <= now() THEN excluded.expires_at ELSE r.expires_at END
    RETURNING count, ceil(extract(epoch FROM expires_at - now()))::int
""")
_SWEEP = text("""
    DELETE FROM rate_limits WHERE key IN
        (SELECT key FROM rate_limits WHERE expires_at < now() LIMIT 100 FOR UPDATE SKIP LOCKED)
""")


def _key(name: str, subject: str) -> str:
    return f"{name}:{hashlib.sha256(subject.lower().encode()).hexdigest()[:32]}"


def network(ip: str | None) -> str:
    """One IPv6 customer owns at least a /64, so counting single addresses would not limit anyone."""
    try:
        addr = ipaddress.ip_address(ip or "")
    except ValueError:
        return "unknown"
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return str(addr) if addr.version == 4 else str(ipaddress.ip_network((addr, 64), strict=False))


def hit(name: str, subject: str, limit: int, window_s: int) -> None:
    """Count one attempt, in its own transaction so that a failed request still counts. 429 when over the limit."""
    with global_session() as s:
        count, wait = s.execute(_HIT, {"key": _key(name, subject), "window": window_s}).one()
    if count > limit:
        raise ApiError(429, "rate_limited", "Too many attempts. Please wait and try again.",
                       headers={"Retry-After": str(max(wait, 1))})
    if count == 1:
        with global_session() as s:
            s.execute(_SWEEP)


def clear(name: str, subject: str) -> None:
    with global_session() as s:
        s.execute(text("DELETE FROM rate_limits WHERE key = :key"), {"key": _key(name, subject)})
