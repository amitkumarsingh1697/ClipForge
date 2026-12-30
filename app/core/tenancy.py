"""Sessions tied to one workspace.

Four layers keep agencies apart (docs/MULTI_TENANCY_DESIGN.md). Two are here:
  * every ORM query and bulk update on a tenant table gets `org_id = <this workspace>` added;
  * each transaction tells PostgreSQL which workspace it works for, and row-level security refuses everything else,
    also for hand-written SQL.
"""
from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event, text
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.core.db import get_engine
from app.core.models import Tenant, TenantOwned


class CrossTenantWrite(RuntimeError):
    pass


class TenantSession(Session):
    def __init__(self, org_id: uuid.UUID, user_id: uuid.UUID | None = None, bind=None):
        if not isinstance(org_id, uuid.UUID):
            raise TypeError("org_id must be a UUID")
        self.org_id, self.user_id = org_id, user_id
        super().__init__(bind=bind or get_engine(), expire_on_commit=False)


@event.listens_for(TenantSession, "after_begin")
def _enter_workspace(session: TenantSession, transaction, connection) -> None:
    # The third argument makes it local to the transaction, so it can't follow a pooled connection to the next request.
    connection.execute(text("SELECT set_config('app.org_id', :org, true), set_config('app.user_id', :usr, true)"),
                       {"org": str(session.org_id), "usr": str(session.user_id or "")})


@event.listens_for(TenantSession, "do_orm_execute")
def _only_this_workspace(state: ORMExecuteState) -> None:
    if state.is_select or state.is_update or state.is_delete:
        org = state.session.org_id
        state.statement = state.statement.options(
            with_loader_criteria(TenantOwned, lambda cls: cls.org_id == org, include_aliases=True),
            with_loader_criteria(Tenant, lambda cls: cls.id == org, include_aliases=True))


@event.listens_for(TenantSession, "before_flush")
def _stamp_new_rows(session: TenantSession, flush_context, instances) -> None:
    for row in [*session.new, *session.dirty, *session.deleted]:
        if not isinstance(row, TenantOwned):
            continue
        if row.org_id is None and row in session.new:
            row.org_id = session.org_id
        elif row.org_id != session.org_id:
            raise CrossTenantWrite(f"{type(row).__name__} belongs to another workspace")


@contextmanager
def tenant_session(org_id: uuid.UUID, user_id: uuid.UUID | None = None) -> Iterator[TenantSession]:
    """One transaction in one workspace. Commits on success, rolls back on an exception."""
    with TenantSession(org_id, user_id) as s, s.begin():
        yield s


@contextmanager
def own_workspaces_session(user_id: uuid.UUID) -> Iterator[Session]:
    """For the workspace switcher. No workspace is entered: the database shows only this person's own memberships and
    those workspaces' names, and refuses every write to tenant tables."""
    with Session(get_engine(), expire_on_commit=False) as s, s.begin():
        s.execute(text("SELECT set_config('app.user_id', :usr, true)"), {"usr": str(user_id)})
        yield s


def workspaces_from(function: str, *args, commit: bool = False) -> list[uuid.UUID]:
    """For work that crosses workspaces: calls a database function that returns workspace ids and nothing else.
    The caller then opens a tenant_session for each of them."""
    if not re.fullmatch(r"system_orgs_[a-z_]+", function):
        raise ValueError(function)
    params = {f"p{i}": a for i, a in enumerate(args)}
    with Session(get_engine()) as s:
        found = list(s.scalars(text(f"SELECT {function}({', '.join(f':{p}' for p in params)})"), params))
        if commit:
            s.commit()
        return found


def claim_from(function: str, *args) -> tuple | None:
    """Calls a database function that hands out one piece of work from any workspace. None when there is none."""
    if not re.fullmatch(r"system_claim_[a-z_]+", function):
        raise ValueError(function)
    params = {f"p{i}": a for i, a in enumerate(args)}
    with Session(get_engine()) as s, s.begin():
        row = s.execute(text(f"SELECT * FROM {function}({', '.join(f':{p}' for p in params)})"), params).one()
    return None if row[0] is None else tuple(row)


def note_payment(provider: str, event_id: str, kind: str, external_id: str | None) -> bool:
    """A payment provider told us something about a subscription of a workspace that we don't know yet. True when this
    is new. The database only marks the subscription, and the courier then asks the provider how it stands."""
    with Session(get_engine()) as s, s.begin():
        return s.scalar(text("SELECT system_note_payment(:p, :e, :k, :x)"),
                        {"p": provider, "e": event_id, "k": kind, "x": external_id})
