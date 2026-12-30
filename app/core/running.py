"""Which background processes run, and the three switches that the people who run ClipForge can turn off."""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import global_session
from app.core.models import Base, now_column

log = logging.getLogger(__name__)
EVERY_S = 30
PR_SET_DUMPABLE = 4


class Heartbeat(Base):
    __tablename__ = "heartbeats"

    name: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str]
    started_at: Mapped[datetime] = now_column()
    seen_at: Mapped[datetime] = now_column()


class Switch(Base):
    __tablename__ = "switches"

    id: Mapped[str] = mapped_column(primary_key=True)
    is_on: Mapped[bool]
    changed_at: Mapped[datetime | None]


def hide_memory() -> None:
    """Linux lets a program read the environment and the memory of others of the same user, also what a process has
    since removed from its own environment. ffmpeg opens files from strangers, so the processes around it opt out."""
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


def switched_on(which: str) -> bool:
    with global_session() as s:
        return s.scalars(select(Switch.is_on).where(Switch.id == which)).one()


def system_problems() -> list[str]:
    """no_worker, no_courier, videos_wait, posts_late. The rules are in the database (0030_health.py)."""
    with global_session() as s:
        return s.scalars(text("SELECT system_problems()")).one()


def report_running(name: str, kind: str, stopping: threading.Event) -> threading.Thread:
    """Says every half minute that this process runs, until it stops."""
    def beat() -> None:
        while not stopping.is_set():
            try:
                with global_session() as s:
                    s.execute(text("INSERT INTO heartbeats (name, kind) VALUES (:n, :k) ON CONFLICT (name) DO UPDATE SET seen_at = now()"),
                              {"n": name, "k": kind})
                    s.execute(text("DELETE FROM heartbeats WHERE seen_at < now() - interval '1 day'"))
            except Exception:
                log.exception("could not report that %s runs", name)
            stopping.wait(EVERY_S)
        try:
            with global_session() as s:
                s.execute(text("DELETE FROM heartbeats WHERE name = :n"), {"n": name})
        except Exception:
            log.exception("could not sign off")
    t = threading.Thread(target=beat, name="heartbeat", daemon=True)
    t.start()
    return t
