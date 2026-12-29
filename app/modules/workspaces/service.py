"""Workspaces, roles, members and invitations.

Rules that hold whatever a role says:
  * a workspace always has at least one active owner, and the owner role can't be edited;
  * nobody can hand out, change or take away a role that can do more than they can themselves;
  * only client-side roles can decide for the client.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update

from app.config import get_settings
from app.core import rate_limit, storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.pictures import check_logo
from app.core.mail import require_mail
from app.core.tenancy import TenantSession, own_workspaces_session, tenant_session
from app.modules.audit.service import record
from app.modules.billing import service as billing
from app.modules.billing import subscriptions
from app.modules.clients.models import Client, ClientAssignment
from app.modules.identity import service as identity
from app.modules.workspaces.models import Invitation, Membership, Organization, Role
from app.modules.workspaces.permissions import CLIENT_ONLY, EXTERNAL_ALLOWED, OWNER, PERMISSIONS, SYSTEM_ROLES

INVITE_FOR = timedelta(days=7)
DAY = 24 * 3600


def _not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"This {what} was not found.")


def _label(user) -> str:
    return f"{user.name} <{user.email}>"


# ---------------------------------------------------------------- entering a workspace
def enter(org_id: uuid.UUID, who: identity.Identity, visitor: identity.Visitor) -> Context:
    """The same 404 for a workspace that doesn't exist and one this person isn't in."""
    with tenant_session(org_id, who.user.id) as s:
        row = s.execute(
            select(Membership, Role).join(Role, Role.id == Membership.role_id)
            .join(Organization, Organization.id == Membership.org_id)
            .where(Membership.user_id == who.user.id, Membership.status == "active",
                   Organization.deleted_at.is_(None))).one_or_none()
    if row is None:
        raise _not_found("workspace")
    member, role = row
    return Context(org_id=org_id, user_id=who.user.id, user_label=_label(who.user), membership_id=member.id,
                   role_key=role.key, permissions=frozenset(role.permissions) & PERMISSIONS,
                   all_clients=role.all_clients, is_external=role.is_external, ip=visitor.ip)


def mine(who: identity.Identity) -> list[Organization]:
    with own_workspaces_session(who.user.id) as s:
        return list(s.scalars(
            select(Organization).join(Membership, Membership.org_id == Organization.id)
            .where(Membership.user_id == who.user.id, Membership.status == "active", Organization.deleted_at.is_(None))
            .order_by(Organization.name)))


def create(who: identity.Identity, visitor: identity.Visitor, name: str, timezone: str) -> uuid.UUID:
    rate_limit.hit("new-workspace", str(who.user.id), 10, DAY)
    org_id = uuid.uuid4()
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "workspace"
    with tenant_session(org_id, who.user.id) as s:
        s.add(Organization(id=org_id, name=name, slug=f"{slug}-{secrets.token_hex(3)}", timezone=timezone))
        s.flush()
        roles = {k: Role(key=k, name=r.name, permissions=sorted(r.permissions), all_clients=r.all_clients,
                         is_external=r.is_external, is_system=True) for k, r in SYSTEM_ROLES.items()}
        s.add_all(roles.values())
        s.flush()
        member = Membership(user_id=who.user.id, role_id=roles[OWNER].id)
        s.add(member)
        s.flush()
        ctx = Context(org_id, who.user.id, _label(who.user), member.id, OWNER, SYSTEM_ROLES[OWNER].permissions, True,
                      False, visitor.ip)
        record(s, ctx, "workspace.created", "workspace", org_id, name=name)
        subscriptions.begin(s, lambda: identity.take_trial(who.user.id))
    return org_id


def get(ctx: Context) -> Organization:
    with ctx.session() as s:
        return s.scalars(select(Organization)).one()


def plan_state(ctx: Context) -> tuple[str, datetime | None]:
    with ctx.session() as s:
        return subscriptions.state(s)


def change(ctx: Context, values: dict) -> Organization:
    with ctx.session() as s:
        org = s.scalars(select(Organization).with_for_update()).one()
        for k, v in values.items():
            setattr(org, k, v)
        record(s, ctx, "workspace.changed", "workspace", org.id, **values)
        return org


def set_logo(ctx: Context, data: bytes | None) -> None:
    """On reports, and on the pages that clients get. None removes it."""
    key = None
    if data is not None:
        check_logo(data)
        key = storage.agency_key(ctx.org_id, "logo")
        storage.put_bytes(key, data, "image/png")
    try:
        with ctx.session() as s:
            org = s.scalars(select(Organization).with_for_update()).one()
            org.logo_key = key  # the database notes the old file in unused_files
            record(s, ctx, "workspace.logo_changed" if key else "workspace.logo_removed", "workspace", org.id)
    except BaseException:
        if key:
            storage.delete(key)
        raise


# ---------------------------------------------------------------- roles
def _may_hand_out(ctx: Context, permissions: set[str], all_clients: bool) -> None:
    # Staff never hold the client's own permissions, so those can't be compared with what the person has
    if set(permissions) - CLIENT_ONLY - ctx.permissions or all_clients and not ctx.all_clients:
        raise ApiError(403, "forbidden", "This role can do more than yours, so you can't give, change or remove it.")


def _valid_role(permissions: set[str], is_external: bool, all_clients: bool) -> None:
    problem = None
    if unknown := permissions - PERMISSIONS:
        problem = f"Unknown permission: {', '.join(sorted(unknown))}"
    elif is_external and (extra := permissions - EXTERNAL_ALLOWED):
        problem = f"Not possible for a client-side role: {', '.join(sorted(extra))}"
    elif not is_external and permissions & CLIENT_ONLY:
        problem = "Only client-side roles can decide for the client."
    elif is_external and all_clients:
        problem = "A client-side role can't see every client."
    if problem:
        raise ApiError(422, "invalid", problem, fields={"permissions": problem})


def _role(s: TenantSession, role_id: uuid.UUID, lock: bool = False) -> Role:
    q = select(Role).where(Role.id == role_id)
    role = s.scalar(q.with_for_update() if lock else q)
    if role is None:
        raise _not_found("role")
    return role


def roles(ctx: Context) -> list[Role]:
    with ctx.session() as s:
        return list(s.scalars(select(Role).order_by(Role.is_system.desc(), Role.name)))


def create_role(ctx: Context, name: str, permissions: set[str], all_clients: bool, is_external: bool) -> Role:
    _valid_role(permissions, is_external, all_clients)
    _may_hand_out(ctx, permissions, all_clients)
    with ctx.session() as s:
        role = Role(key=f"custom_{secrets.token_hex(4)}", name=name, permissions=sorted(permissions),
                    all_clients=all_clients, is_external=is_external)
        s.add(role)
        s.flush()
        record(s, ctx, "role.created", "role", role.id, name=name, permissions=role.permissions)
        return role


def change_role(ctx: Context, role_id: uuid.UUID, name: str | None, permissions: set[str] | None,
                all_clients: bool | None) -> Role:
    with ctx.session() as s:
        role = _role(s, role_id, lock=True)
        if role.key == OWNER:
            raise ApiError(409, "wrong_state", "The owner role can't be changed.")
        _may_hand_out(ctx, set(role.permissions), role.all_clients)
        before = role.permissions
        new = set(before) if permissions is None else permissions
        everyone = role.all_clients if all_clients is None else all_clients
        _valid_role(new, role.is_external, everyone)
        _may_hand_out(ctx, new, everyone)
        role.name, role.permissions, role.all_clients = name or role.name, sorted(new), everyone
        record(s, ctx, "role.changed", "role", role.id, name=role.name, all_clients=everyone,
               added=sorted(new - set(before)), removed=sorted(set(before) - new))
        return role


# ---------------------------------------------------------------- members
def members(ctx: Context) -> list[dict]:
    with ctx.session() as s:
        rows = s.execute(select(Membership, Role).join(Role, Role.id == Membership.role_id)
                         .order_by(Membership.created_at)).all()
        clients: dict[uuid.UUID, list[uuid.UUID]] = {}
        visible = select(ClientAssignment.client_id).where(ClientAssignment.membership_id == ctx.membership_id)
        q = select(ClientAssignment)
        for a in s.scalars(q if ctx.all_clients else q.where(ClientAssignment.client_id.in_(visible))):
            clients.setdefault(a.membership_id, []).append(a.client_id)
    people = identity.people(m.user_id for m, _ in rows)
    return [{"id": m.id, "user_id": m.user_id, "name": people[m.user_id].name, "email": people[m.user_id].email,
             "role_id": r.id, "role": r.name, "status": m.status, "client_ids": clients.get(m.id, []),
             "created_at": m.created_at} for m, r in rows if m.user_id in people]


def _lock_member(s: TenantSession, ctx: Context, member_id: uuid.UUID) -> tuple[Membership, Role]:
    # One member change at a time in a workspace, so two owners can't remove each other at the same moment
    s.execute(select(Organization.id).with_for_update())
    row = s.execute(select(Membership, Role).join(Role, Role.id == Membership.role_id)
                    .where(Membership.id == member_id)).one_or_none()
    if row is None:
        raise _not_found("member")
    member, role = row
    _may_hand_out(ctx, set(role.permissions), role.all_clients)
    return member, role


def _keep_an_owner(s: TenantSession) -> None:
    s.flush()
    if not s.scalar(select(func.count()).select_from(Membership).join(Role, Role.id == Membership.role_id)
                    .where(Role.key == OWNER, Membership.status == "active")):
        raise ApiError(409, "last_owner", "A workspace needs at least one owner. Make someone else an owner first.")


def change_member(ctx: Context, member_id: uuid.UUID, role_id: uuid.UUID | None, status: str | None) -> None:
    with ctx.session() as s:
        member, before = _lock_member(s, ctx, member_id)
        old_status = member.status
        if role_id and role_id != before.id:
            role = _role(s, role_id)
            _may_hand_out(ctx, set(role.permissions), role.all_clients)
            member.role_id = role.id
            record(s, ctx, "member.role_changed", "member", member.id, before=before.name, after=role.name)
        if status and status != member.status:
            member.status = status
            record(s, ctx, f"member.{'suspended' if status == 'suspended' else 'restored'}", "member", member.id)
        _keep_an_owner(s)
        s.flush()
        after = _role(s, member.role_id)
        was, now = (not r.is_external and st == "active" for r, st in ((before, old_status), (after, member.status)))
        if now and not was:
            billing.need(s, "seats", 0)


def remove_member(ctx: Context, member_id: uuid.UUID) -> None:
    with ctx.session() as s:
        member, role = _lock_member(s, ctx, member_id)
        s.delete(member)
        record(s, ctx, "member.removed", "member", member_id, user_id=str(member.user_id), role=role.name)
        _keep_an_owner(s)


# ---------------------------------------------------------------- invitations
def _open():
    return Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None), Invitation.expires_at > datetime.now(UTC)


def invitations(ctx: Context) -> list[Invitation]:
    with ctx.session() as s:
        return list(s.scalars(select(Invitation).where(*_open()).order_by(Invitation.created_at.desc())))


def invite(ctx: Context, email: str, role_id: uuid.UUID, client_ids: list[uuid.UUID]
           ) -> tuple[Invitation, identity.Mail]:
    """Inviting the same address again replaces the earlier invitation."""
    require_mail()
    rate_limit.hit("invite", str(ctx.org_id), 100, DAY)
    rate_limit.hit("invite-to", f"{ctx.org_id} {email}", 5, DAY)
    now = datetime.now(UTC)
    user = identity.find_by_email(email)
    # The workspace is part of the token, because the invitation can only be read from inside its workspace
    token = f"{ctx.org_id.hex}.{secrets.token_urlsafe(32)}"
    with ctx.session() as s:
        org = s.scalars(select(Organization).with_for_update()).one()
        role = _role(s, role_id)
        _may_hand_out(ctx, set(role.permissions), role.all_clients)
        wanted = set(client_ids)
        if wanted != set(s.scalars(select(Client.id).where(Client.id.in_(wanted)))):
            raise _not_found("client")
        if user and s.scalar(select(Membership.id).where(Membership.user_id == user.id)):
            raise ApiError(409, "already_member", "This person is already in the workspace.")
        s.execute(update(Invitation).where(Invitation.email == email, Invitation.accepted_at.is_(None),
                                           Invitation.revoked_at.is_(None)).values(revoked_at=now))
        if not role.is_external:
            billing.need(s, "seats")
        inv = Invitation(email=email, role_id=role.id, client_ids=sorted(wanted), invited_by=ctx.user_id,
                         token_hash=hashlib.sha256(token.encode()).digest(), expires_at=now + INVITE_FOR)
        s.add(inv)
        s.flush()
        record(s, ctx, "member.invited", "invitation", inv.id, email=email, role=role.name)
        link = f"{get_settings().public_url.rstrip('/')}/invitation#token={token}"
        return inv, identity.Mail(email, f"Invitation to {org.name} on ClipForge",
                                  f"You are invited to join \"{org.name}\" on ClipForge as {role.name}.\n\n{link}\n\n"
                                  f"The link works for 7 days, for an account with the email {email}.\n"
                                  "If you did not expect this, ignore this email.\n")


def revoke_invitation(ctx: Context, invitation_id: uuid.UUID) -> None:
    with ctx.session() as s:
        email = s.scalar(update(Invitation).where(Invitation.id == invitation_id, *_open())
                         .values(revoked_at=datetime.now(UTC)).returning(Invitation.email))
        if email is None:
            raise _not_found("invitation")
        record(s, ctx, "invitation.revoked", "invitation", invitation_id, email=email)


def accept_invitation(who: identity.Identity, visitor: identity.Visitor, token: str) -> uuid.UUID:
    expired = ApiError(400, "link_expired", "This invitation has expired or was already used. Ask for a new one.")
    rate_limit.hit("accept", str(who.user.id), 30, 3600)
    try:
        org_id = uuid.UUID(hex=token.partition(".")[0])
    except ValueError:
        raise expired from None
    with tenant_session(org_id, who.user.id) as s:
        s.execute(select(Organization.id).with_for_update())
        inv = s.scalar(select(Invitation).join(Organization, Organization.id == Invitation.org_id).where(
            Invitation.token_hash == hashlib.sha256(token.encode()).digest(), *_open(),
            Organization.deleted_at.is_(None)))
        if inv is None:
            raise expired
        if inv.email.lower() != who.user.email.lower():
            raise ApiError(403, "wrong_account", "This invitation is for another email address. Sign in with that one.")
        inv.accepted_at = datetime.now(UTC)
        if s.scalar(select(Membership.id).where(Membership.user_id == who.user.id)):
            raise ApiError(409, "already_member", "You are already in this workspace.")
        if not _role(s, inv.role_id).is_external:  # the plan may have become smaller since
            s.flush()
            billing.need(s, "seats")
        member = Membership(user_id=who.user.id, role_id=inv.role_id)
        s.add(member)
        s.flush()
        # Clients deleted since the invitation are left out
        s.add_all(ClientAssignment(client_id=c, membership_id=member.id)
                  for c in s.scalars(select(Client.id).where(Client.id.in_(inv.client_ids))))
        role = _role(s, inv.role_id)
        ctx = Context(org_id, who.user.id, _label(who.user), member.id, role.key, frozenset(), role.all_clients,
                      role.is_external, visitor.ip)
        record(s, ctx, "member.joined", "member", member.id, role=role.name)
    return org_id
