"""Deleting a workspace or an account.

A deleted workspace is out of reach at once: nobody gets in, links to clips and reports stop, planned posts are
cancelled, and no more money is taken. For 30 days its owners can bring it back. Then the courier erases it: it withdraws
the permissions at the platforms, empties the storage, and the database deletes the rows. Only the invoices are kept,
because the law asks for them.
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core import rate_limit, storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession, own_workspaces_session, tenant_session, workspaces_from
from app.modules.audit.service import record
from app.modules.billing import subscriptions
from app.modules.drive import service as drive
from app.modules.identity import service as identity
from app.modules.identity.service import Mail
from app.modules.leaving.models import Export
from app.modules.posts import service as posts
from app.modules.production import jobs
from app.modules.social import service as social
from app.modules.social.platforms import base
from app.modules.workspaces.models import Membership, Organization, Role
from app.modules.workspaces.permissions import OWNER

log = logging.getLogger(__name__)
KEPT = timedelta(days=30)  # system_orgs_to_erase in the database has the same number
DAY = 86_400


# ---------------------------------------------------------------- the download
def exports(ctx: Context) -> list[Export]:
    with ctx.session() as s:
        return list(s.scalars(select(Export).order_by(Export.created_at.desc()).limit(5)))


def ask_for_export(ctx: Context) -> None:
    rate_limit.hit("export", str(ctx.org_id), 5, DAY)
    with ctx.session() as s:
        s.execute(select(Organization.id).with_for_update())
        if s.scalar(select(Export.id).where(Export.status.in_(("waiting", "running")))):
            raise ApiError(409, "wrong_state", "One is being made already.")
        s.add(Export(id=(new := uuid.uuid4()), requested_by=ctx.user_id))
        record(s, ctx, "workspace.export_made", "workspace", new)


def export_link(ctx: Context, export_id: uuid.UUID) -> str:
    with ctx.session() as s:
        row = s.scalar(select(Export).where(Export.id == export_id, Export.status == "ready", Export.expires_at > func.now()))
        if row is None:
            raise ApiError(404, "not_found", "This download is not there any more.")
        name = s.scalar(select(Organization.slug))
        record(s, ctx, "workspace.export_fetched", "workspace", row.id)
        return storage.link(row.object_key, "application/zip", f"clipforge-{name}-{row.created_at:%Y-%m-%d}.zip")


# ---------------------------------------------------------------- a workspace
def _owners(s: TenantSession) -> list[uuid.UUID]:
    return list(s.scalars(select(Membership.user_id).join(Role, Role.id == Membership.role_id)
                          .where(Role.key == OWNER, Membership.status == "active")))


def _day(at: datetime) -> str:
    return subscriptions.day(at, "Asia/Kolkata")


def delete_workspace(ctx: Context, who: identity.Identity, name: str, password: str, url: str) -> tuple[datetime, list[Mail]]:
    """(when it is erased, what the owners are told)"""
    identity.check_password(who, password)
    with ctx.session() as s:
        org = s.scalars(select(Organization).with_for_update()).one()
        if name.strip().casefold() != org.name.strip().casefold():
            raise ApiError(422, "invalid", "This is not the workspace's name.", fields={"name": "This is not the workspace's name."})
        org.deleted_at = s.scalar(select(func.now()))
        posts.stop_all(s)
        jobs.stop_all(s)
        subscriptions.end_all(s)
        record(s, ctx, "workspace.deleted", "workspace", org.id, name=org.name)
        gone = org.deleted_at + KEPT
        people = identity.people(_owners(s))
        log.info("workspace %s deleted by %s", org.id, ctx.user_id)
        return gone, [Mail(u.email, f"{org.name} was deleted",
                           f"{who.user.name} deleted the ClipForge workspace {org.name}. No more payments are taken, and planned posts are "
                           f"cancelled.\n\nIt can be brought back until {_day(gone)}, under \"Your account\":\n\n{url}/account\n\n"
                           "After that, its videos, clips and all other data are erased for good.\n") for u in people.values()]


def deleted(who: identity.Identity) -> list[tuple[Organization, datetime]]:
    """Workspaces that this owner can bring back."""
    with own_workspaces_session(who.user.id) as s:
        rows = list(s.scalars(select(Organization).join(Membership, Membership.org_id == Organization.id).where(
            Membership.user_id == who.user.id, Membership.status == "active", Organization.deleted_at.is_not(None))
            .order_by(Organization.deleted_at)))
    found = []
    for org in rows:
        with tenant_session(org.id, who.user.id) as s:
            if org.deleted_at + KEPT > datetime.now(UTC) and who.user.id in _owners(s):
                found.append((org, org.deleted_at + KEPT))
    return found


def restore(who: identity.Identity, visitor: identity.Visitor, org_id: uuid.UUID) -> None:
    with tenant_session(org_id, who.user.id) as s:
        org = s.scalar(select(Organization).with_for_update())
        if org is None or org.deleted_at is None or org.deleted_at + KEPT <= datetime.now(UTC) or who.user.id not in _owners(s):
            raise ApiError(404, "not_found", "This workspace can't be brought back.")
        org.deleted_at = None
        member = s.scalar(select(Membership).where(Membership.user_id == who.user.id))
        by = Context(org_id, who.user.id, f"{who.user.name} <{who.user.email}>", member.id, OWNER, frozenset(), True, False, visitor.ip)
        record(s, by, "workspace.restored", "workspace", org.id, name=org.name)


# ---------------------------------------------------------------- an account
def delete_account(who: identity.Identity, visitor: identity.Visitor, password: str) -> Mail:
    """The person leaves every workspace. What they made there belongs to the agency and stays."""
    identity.check_password(who, password)
    with own_workspaces_session(who.user.id) as s:
        mine = list(s.scalars(select(Organization).join(Membership, Membership.org_id == Organization.id)
                              .where(Membership.user_id == who.user.id)))
    for org in mine:  # all of them first, so that nobody is halfway out
        with tenant_session(org.id, who.user.id) as s:
            if org.deleted_at is None and _owners(s) == [who.user.id]:
                raise ApiError(409, "last_owner", f"You are the only owner of “{org.name}”. Make someone else an owner, or delete the workspace first.")
    for org in mine:
        with tenant_session(org.id, who.user.id) as s:
            s.scalar(select(Organization.id).with_for_update())
            member = s.scalar(select(Membership).where(Membership.user_id == who.user.id))
            if member is None:
                continue
            if org.deleted_at is None and _owners(s) == [who.user.id]:  # the other owner left a moment ago
                raise ApiError(409, "last_owner", f"You are the only owner of “{org.name}” now. Please try again.")
            by = Context(org.id, who.user.id, f"{who.user.name} <{who.user.email}>", member.id, "", frozenset(), True, False, visitor.ip)
            record(s, by, "member.left", "member", member.id)
            s.delete(member)
    return identity.erase(who)


# ---------------------------------------------------------------- for the courier
def erase_due() -> None:
    for org_id in workspaces_from("system_orgs_to_erase"):
        try:
            with tenant_session(org_id) as s:
                if not subscriptions.all_ended(s):
                    log.warning("workspace %s waits: its subscription is not cancelled yet", org_id)
                    continue
            social.give_back(org_id)
            drive.give_back(org_id)
            storage.erase_workspace(org_id)
            if workspaces_from("system_orgs_erase", org_id, commit=True) == [org_id]:
                log.info("workspace %s was erased", org_id)
        except base.PlatformError as e:
            log.warning("workspace %s waits: %s", org_id, e)
        except Exception:  # one problem must not stop the others
            log.exception("workspace %s could not be erased", org_id)
