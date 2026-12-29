from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Body, Depends

from app.core import storage
from app.core.context import Context
from app.core.mail import send_later
from app.modules.identity.deps import From, SignedInUser
from app.modules.workspaces import schemas, service
from app.modules.workspaces.deps import Member, require

router = APIRouter(tags=["workspaces"])
ManageOrg = Annotated[Context, Depends(require("org.manage"))]
ManageMembers = Annotated[Context, Depends(require("members.manage"))]
SeeMembers = Annotated[Context, Depends(require("members.manage", "clients.manage"))]


def _workspace(ctx: Context) -> schemas.WorkspaceOut:
    org = service.get(ctx)
    state, until = ("ok", None) if ctx.is_external else service.plan_state(ctx)  # the client's people have no part in it
    return schemas.WorkspaceOut(
        id=org.id, name=org.name, slug=org.slug, timezone=org.timezone, retention_days=org.retention_days,
        logo_url=org.logo_key and storage.link(org.logo_key, "image/png"), created_at=org.created_at,
        plan_state=state, plan_until=until,
        me=schemas.Me(membership_id=ctx.membership_id, role=ctx.role_key, permissions=sorted(ctx.permissions),
                      all_clients=ctx.all_clients, is_external=ctx.is_external))


@router.get("/orgs")
def my_workspaces(who: SignedInUser) -> schemas.WorkspaceList:
    return schemas.WorkspaceList(items=[schemas.WorkspaceItem.model_validate(o) for o in service.mine(who)])


@router.post("/orgs", status_code=201)
def create_workspace(body: schemas.NewWorkspace, who: SignedInUser, visitor: From) -> schemas.WorkspaceOut:
    org_id = service.create(who, visitor, body.name, body.timezone)
    return _workspace(service.enter(org_id, who, visitor))


@router.post("/invitations/accept")
def accept_invitation(body: schemas.AcceptInvitation, who: SignedInUser, visitor: From) -> schemas.WorkspaceOut:
    org_id = service.accept_invitation(who, visitor, body.token)
    return _workspace(service.enter(org_id, who, visitor))


@router.get("/orgs/{org_id}")
def get_workspace(ctx: Member) -> schemas.WorkspaceOut:
    return _workspace(ctx)


@router.patch("/orgs/{org_id}")
def change_workspace(body: schemas.WorkspacePatch, ctx: ManageOrg) -> schemas.WorkspaceOut:
    service.change(ctx, body.model_dump(exclude_none=True))
    return _workspace(ctx)


@router.put("/orgs/{org_id}/logo")
def set_workspace_logo(picture: Annotated[bytes, Body(media_type="image/png")], ctx: ManageOrg) -> schemas.WorkspaceOut:
    service.set_logo(ctx, picture)
    return _workspace(ctx)


@router.delete("/orgs/{org_id}/logo")
def remove_workspace_logo(ctx: ManageOrg) -> schemas.WorkspaceOut:
    service.set_logo(ctx, None)
    return _workspace(ctx)


@router.get("/orgs/{org_id}/roles")
def list_roles(ctx: SeeMembers) -> schemas.RoleList:
    return schemas.RoleList(items=[schemas.RoleOut.model_validate(r) for r in service.roles(ctx)])


@router.post("/orgs/{org_id}/roles", status_code=201)
def create_role(body: schemas.NewRole, ctx: ManageMembers) -> schemas.RoleOut:
    return schemas.RoleOut.model_validate(
        service.create_role(ctx, body.name, body.permissions, body.all_clients, body.is_external))


@router.patch("/orgs/{org_id}/roles/{role_id}")
def change_role(role_id: uuid.UUID, body: schemas.RolePatch, ctx: ManageMembers) -> schemas.RoleOut:
    return schemas.RoleOut.model_validate(
        service.change_role(ctx, role_id, body.name, body.permissions, body.all_clients))


@router.get("/orgs/{org_id}/members")
def list_members(ctx: SeeMembers) -> schemas.MemberList:
    return schemas.MemberList(items=[schemas.MemberOut(**m) for m in service.members(ctx)])


@router.patch("/orgs/{org_id}/members/{member_id}", status_code=204)
def change_member(member_id: uuid.UUID, body: schemas.MemberPatch, ctx: ManageMembers) -> None:
    service.change_member(ctx, member_id, body.role_id, body.status)


@router.delete("/orgs/{org_id}/members/{member_id}", status_code=204)
def remove_member(member_id: uuid.UUID, ctx: ManageMembers) -> None:
    service.remove_member(ctx, member_id)


@router.get("/orgs/{org_id}/invitations")
def list_invitations(ctx: ManageMembers) -> schemas.InvitationList:
    return schemas.InvitationList(items=[schemas.InvitationOut.model_validate(i) for i in service.invitations(ctx)])


@router.post("/orgs/{org_id}/invitations", status_code=201)
def invite(body: schemas.NewInvitation, ctx: ManageMembers, tasks: BackgroundTasks) -> schemas.InvitationOut:
    invitation, mail = service.invite(ctx, body.email, body.role_id, body.client_ids)
    tasks.add_task(send_later, mail.to, mail.subject, mail.body)
    return schemas.InvitationOut.model_validate(invitation)


@router.delete("/orgs/{org_id}/invitations/{invitation_id}", status_code=204)
def revoke_invitation(invitation_id: uuid.UUID, ctx: ManageMembers) -> None:
    service.revoke_invitation(ctx, invitation_id)
