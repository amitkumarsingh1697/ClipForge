from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.config import get_settings
from app.core.context import Context
from app.modules.social import platforms, service
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input

router = APIRouter(prefix="/orgs/{org_id}", tags=["social accounts"])
See = Annotated[Context, Depends(require("sources.create", "review.internal", "accounts.connect"))]
Connect = Annotated[Context, Depends(require("accounts.connect"))]
Platform = Literal["youtube", "instagram", "facebook", "tiktok"]
Provider = Literal["google", "meta", "tiktok"]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    client_id: uuid.UUID
    platform: Platform
    display_name: str
    status: Literal["connected", "needs_reconnect"]
    expires_at: datetime | None  # by then somebody has to connect it again
    last_error: str | None
    last_checked_at: datetime | None
    connected_at: datetime


class SocialProvider(BaseModel):
    provider: Provider
    platforms: list[Platform]
    configured: bool  # false: whoever runs this server has to register ClipForge with this company first


class Accounts(BaseModel):
    items: list[AccountOut]
    providers: list[SocialProvider]
    test_mode: bool  # stand-ins on this computer are used, and nothing reaches a real platform


class Start(Input):
    provider: Provider


class SignIn(BaseModel):
    url: str


class Return(Input):
    state: Text
    code: Text


class Option(BaseModel):
    platform: Platform
    external_id: str
    name: str


class SignInAccounts(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    provider: Provider
    accounts: list[Option]


class Pick(Input):
    platform: Platform
    external_id: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Choice(Input):
    accounts: Annotated[list[Pick], Field(min_length=1, max_length=200)]


@router.get("/social-accounts")
def list_accounts(ctx: See, client_id: uuid.UUID | None = None) -> Accounts:
    return Accounts(
        items=[AccountOut.model_validate(a) for a in service.accounts(ctx, client_id)],
        providers=[SocialProvider(provider=k, platforms=list(p.PLATFORMS), configured=p.configured())
                   for k, p in platforms.PROVIDERS.items()],
        test_mode=bool(get_settings().platforms_test_url))


@router.post("/clients/{client_id}/social-accounts/sign-in")
def start_sign_in(client_id: uuid.UUID, body: Start, ctx: Connect) -> SignIn:
    """Send the browser to `url`. The platform sends it back to /connect with `state` and `code`."""
    return SignIn(url=service.start(ctx, client_id, body.provider))


@router.post("/social-connections/finish")
def finish_sign_in(body: Return, ctx: Connect) -> SignInAccounts:
    """What this login may use. Nothing is connected before one of these is chosen."""
    row, found = service.finish(ctx, body.state, body.code)
    return SignInAccounts(id=row.id, client_id=row.client_id, provider=row.provider,
                   accounts=[Option(platform=f.platform, external_id=f.external_id, name=f.name) for f in found])


@router.post("/social-connections/{connection_id}/choose")
def choose_accounts(connection_id: uuid.UUID, body: Choice, ctx: Connect) -> Accounts:
    client_id = service.choose(ctx, connection_id, {(a.platform, a.external_id) for a in body.accounts})
    return list_accounts(ctx, client_id)


@router.post("/social-accounts/{account_id}/check")
def check_account(account_id: uuid.UUID, ctx: Connect) -> AccountOut:
    """Ask the platform now."""
    return AccountOut.model_validate(service.check_now(ctx, account_id))


@router.delete("/social-accounts/{account_id}", status_code=204)
def disconnect_account(account_id: uuid.UUID, ctx: Connect) -> None:
    service.disconnect(ctx, account_id)
