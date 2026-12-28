"""Clients of an agency, and which members work on them. An unassigned client looks exactly like a missing one."""
from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import Select, delete, select

from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.audit.service import record
from app.modules.billing import service as billing
from app.modules.clients.models import Client, ClientAssignment
from app.modules.identity import service as identity
from app.modules.workspaces.models import Membership, Role


def visible_ids(ctx: Context) -> Select:
    """The ids of the clients this member may see, for use in an IN (...)."""
    if ctx.all_clients:
        return select(Client.id)
    return select(ClientAssignment.client_id).where(ClientAssignment.membership_id == ctx.membership_id)


def load(s: TenantSession, ctx: Context, client_id: uuid.UUID, lock: bool = False) -> Client:
    """The one way to get a client by id."""
    q = select(Client).where(Client.id == client_id, Client.id.in_(visible_ids(ctx)))
    client = s.scalar(q.with_for_update() if lock else q)
    if client is None:
        raise ApiError(404, "not_found", "This client was not found.")
    return client


def clients(ctx: Context, limit: int, after: tuple[str, uuid.UUID] | None, status: str | None) -> list[Client]:
    q = select(Client).where(Client.id.in_(visible_ids(ctx))).order_by(Client.name, Client.id).limit(limit)
    if after:
        name, last = after
        q = q.where((Client.name > name) | (Client.name == name) & (Client.id > last))
    q = q.where(Client.status == status) if status else q.where(Client.status != "archived")
    with ctx.session() as s:
        return list(s.scalars(q))


def get(ctx: Context, client_id: uuid.UUID) -> Client:
    with ctx.session() as s:
        return load(s, ctx, client_id)


def _can_open(client_id: uuid.UUID) -> Select:
    assigned = select(ClientAssignment.membership_id).where(ClientAssignment.client_id == client_id)
    return (select(Membership, Role).join(Role, Role.id == Membership.role_id)
            .where(Membership.status == "active", Role.all_clients | Membership.id.in_(assigned)))


def _staff(client_id: uuid.UUID) -> Select:
    """The agency's own people who can open this client."""
    return _can_open(client_id).where(Role.is_external.is_(False))


def people(s: TenantSession, client_id: uuid.UUID) -> list[tuple[Membership, Role]]:
    """Everyone who can open this client, also on the client's side."""
    return [(m, r) for m, r in s.execute(_can_open(client_id))]


def staff(ctx: Context, client_id: uuid.UUID) -> list[dict]:
    """Who can be given work for this client."""
    with ctx.session() as s:
        load(s, ctx, client_id)
        rows = s.execute(_staff(client_id)).all()
    users_by_id = identity.people(m.user_id for m, _ in rows)
    found = [{"id": m.id, "name": users_by_id[m.user_id].name, "role": r.name} for m, r in rows if m.user_id in users_by_id]
    return sorted(found, key=lambda p: p["name"].lower())


def check_staff(s: TenantSession, client_id: uuid.UUID, member_id: uuid.UUID | None) -> None:
    """Work can only be given to someone who can open it."""
    if member_id and s.execute(_staff(client_id).where(Membership.id == member_id)).one_or_none() is None:
        raise ApiError(404, "not_found", "This person doesn't work on this client.")


def external_users(ctx: Context, user_ids: Iterable[uuid.UUID | None]) -> set[uuid.UUID]:
    """Which of these people sit on the client's side."""
    with ctx.session() as s:
        return set(s.scalars(select(Membership.user_id).join(Role, Role.id == Membership.role_id)
                             .where(Membership.user_id.in_({u for u in user_ids if u}), Role.is_external)))


def names(ctx: Context, member_ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, dict]:
    """The names of these members, for showing next to their work."""
    wanted = {m for m in member_ids if m}
    if not wanted:
        return {}
    with ctx.session() as s:
        users = dict(s.execute(select(Membership.id, Membership.user_id).where(Membership.id.in_(wanted))).all())
    users_by_id = identity.people(users.values())
    return {m: {"id": m, "name": users_by_id[u].name} for m, u in users.items() if u in users_by_id}


def _attest(ctx: Context, client: Client, values: dict) -> None:
    """The agency states that the client allows it to process and publish their videos."""
    if values.pop("rights_attested", False) and not client.rights_attested_at:
        client.rights_attested_by, client.rights_attested_at = ctx.user_id, datetime.now(UTC)


def create(ctx: Context, values: dict) -> Client:
    with ctx.session() as s:
        billing.need(s, "clients")
        client = Client()
        _attest(ctx, client, values)
        for k, v in values.items():
            setattr(client, k, v)
        s.add(client)
        s.flush()
        if not ctx.all_clients:  # otherwise it would vanish for the person who made it
            s.add(ClientAssignment(client_id=client.id, membership_id=ctx.membership_id))
        record(s, ctx, "client.created", "client", client.id, client_id=client.id, name=client.name,
               rights_attested=bool(client.rights_attested_at))
        return client


def change(ctx: Context, client_id: uuid.UUID, values: dict) -> Client:
    with ctx.session() as s:
        if values.get("status", "archived") != "archived" and load(s, ctx, client_id).status == "archived":
            billing.need(s, "clients")
        client = load(s, ctx, client_id, lock=True)
        record(s, ctx, "client.changed", "client", client.id, client_id=client.id, **values)
        _attest(ctx, client, values)
        for k, v in values.items():
            setattr(client, k, v)
        client.updated_at = datetime.now(UTC)
        return client


def team(ctx: Context, client_id: uuid.UUID) -> list[uuid.UUID]:
    with ctx.session() as s:
        load(s, ctx, client_id)
        return list(s.scalars(select(ClientAssignment.membership_id).where(ClientAssignment.client_id == client_id)
                              .order_by(ClientAssignment.membership_id)))


def set_team(ctx: Context, client_id: uuid.UUID, member_ids: set[uuid.UUID]) -> None:
    """Replaces the list. Members whose role sees every client don't need to be on it."""
    with ctx.session() as s:
        load(s, ctx, client_id, lock=True)
        if member_ids != set(s.scalars(select(Membership.id).where(Membership.id.in_(member_ids)))):
            raise ApiError(404, "not_found", "One of these members was not found.")
        before = set(s.scalars(select(ClientAssignment.membership_id).where(ClientAssignment.client_id == client_id)))
        if not ctx.all_clients and ctx.membership_id not in member_ids:
            raise ApiError(409, "wrong_state", "You can't take yourself off this client. Ask an owner or admin.")
        s.execute(delete(ClientAssignment).where(ClientAssignment.client_id == client_id,
                                                 ClientAssignment.membership_id.in_(before - member_ids)))
        s.add_all(ClientAssignment(client_id=client_id, membership_id=m) for m in member_ids - before)
        record(s, ctx, "client.team_changed", "client", client_id, client_id=client_id,
               added=sorted(str(m) for m in member_ids - before), removed=sorted(str(m) for m in before - member_ids))
