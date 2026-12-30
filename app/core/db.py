"""PostgreSQL access for the hosted edition.

Product modules must not import this file (CI checks it): they use app.core.tenancy, which ties every query to one
workspace. Only the identity module may open a global session, because sign-in happens before a workspace is known.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.config import get_settings


class UnsafeDatabaseRole(RuntimeError):
    pass


def _refuse_unsafe_role(engine: Engine) -> None:
    """Row-level security does not apply to superusers, BYPASSRLS roles, or roles that can act as the table owner.
    Running with one of those would switch off the last layer of tenant isolation without any sign, so don't start."""
    with engine.connect() as c:
        bypasses = c.scalar(text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"))
        owns = c.scalar(text(
            "SELECT EXISTS (SELECT 1 FROM pg_class c WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace"
            " AND pg_has_role(current_user, c.relowner, 'MEMBER'))"))
    if bypasses or owns:
        raise UnsafeDatabaseRole("DATABASE_URL must use a login that is only a member of clipforge_app, "
                                 "not the owner of the tables or a superuser")


def make_engine(url: str) -> Engine:
    engine = create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5,
                           connect_args={"connect_timeout": 5, "options": "-c statement_timeout=30000 -c lock_timeout=5000"
                                                    " -c idle_in_transaction_session_timeout=60000"})
    try:
        _refuse_unsafe_role(engine)
    except BaseException:
        engine.dispose()
        raise
    return engine


@lru_cache
def get_engine() -> Engine:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return make_engine(url)


@contextmanager
def global_session() -> Iterator[Session]:
    """A transaction with no workspace: global tables work, tenant tables look empty. Commits on success."""
    with Session(get_engine(), expire_on_commit=False) as s, s.begin():
        yield s
