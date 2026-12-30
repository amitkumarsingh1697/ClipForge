"""The clients' accounts: connecting them, and noticing in time when a permission is gone."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from app.config import get_settings
from app.core import rate_limit
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.audit.service import record
from app.modules.clients import service as clients
from app.modules.credentials import service as credentials
from app.modules.credentials.models import Credential
from app.modules.notifications import service as notifications
from app.modules.social import platforms
from app.modules.social.models import SocialAccount, SocialConnection
from app.modules.social.platforms import base

log = logging.getLogger(__name__)
SIGN_IN_FOR = timedelta(minutes=20)
CHECK_EVERY, CHECK_AGAIN = timedelta(hours=6), timedelta(minutes=20)
WARN_BEFORE = timedelta(days=7)


def _now() -> datetime:
    return datetime.now(UTC)


def _hash(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def _redirect() -> str:
    return f"{get_settings().public_url.rstrip('/')}/connect"


def accounts(ctx: Context, client_id: uuid.UUID | None) -> list[SocialAccount]:
    q = select(SocialAccount).where(SocialAccount.client_id.in_(clients.visible_ids(ctx)), SocialAccount.status != "disconnected")
    if client_id:
        q = q.where(SocialAccount.client_id == client_id)
    with ctx.session() as s:
        return list(s.scalars(q.order_by(SocialAccount.platform, SocialAccount.display_name, SocialAccount.id).limit(1000)))


# ---------------------------------------------------------------- connecting
def start(ctx: Context, client_id: uuid.UUID, provider: str) -> str:
    """The platform's address where this person signs in and agrees."""
    with ctx.session() as s:
        clients.load(s, ctx, client_id)
    if not platforms.PROVIDERS[provider].configured():
        raise ApiError(503, "not_configured", "This platform is not set up on this server yet.")
    rate_limit.hit("social-connect", str(ctx.user_id), 60, 3600)
    # The workspace is part of the state, because the answer can only be used inside of it
    state, verifier = f"{ctx.org_id.hex}.{secrets.token_urlsafe(32)}", secrets.token_urlsafe(64)
    with ctx.session() as s:
        s.add(SocialConnection(client_id=client_id, user_id=ctx.user_id, provider=provider, state_hash=_hash(state),
                               verifier=verifier, expires_at=_now() + SIGN_IN_FOR))
    challenge = base64.urlsafe_b64encode(_hash(verifier)).rstrip(b"=").decode()
    return platforms.PROVIDERS[provider].sign_in_url(state, challenge, _redirect())


CLOSED = "This sign-in is too old, or it was started by someone else. Please start again."


def finish(ctx: Context, state: str, code: str) -> tuple[SocialConnection, list[base.Found]]:
    """The person came back from the platform. Only who started it can go on, and only once."""
    with ctx.session() as s:
        row = s.scalar(select(SocialConnection).where(
            SocialConnection.state_hash == _hash(state), SocialConnection.user_id == ctx.user_id,
            SocialConnection.expires_at > _now(), SocialConnection.client_id.in_(clients.visible_ids(ctx))).with_for_update())
        if row is None:
            raise ApiError(404, "sign_in_closed", CLOSED)
        row.state_hash = secrets.token_bytes(32)  # used
    try:
        found = platforms.PROVIDERS[row.provider].finish(code, row.verifier, _redirect())
    except base.PlatformError as e:
        raise ApiError(502 if isinstance(e, base.Unavailable) else 422, "platform_refused", str(e)) from None
    if not found:
        raise ApiError(422, "no_accounts", {
            "google": "This Google login has no YouTube channel.",
            "meta": "This login manages no Facebook Page. Instagram accounts must be professional accounts that are linked to a Page.",
            "tiktok": "No TikTok account was found."}[row.provider])
    with ctx.session() as s:
        saved = credentials.add(s, "social", row.provider, json.dumps([asdict(f) for f in found]))
        row = s.merge(row)
        row.credential_id, row.expires_at = saved.id, _now() + SIGN_IN_FOR
    return row, found


def choose(ctx: Context, connection_id: uuid.UUID, wanted: set[tuple[str, str]]) -> uuid.UUID:
    """Connects the chosen accounts to the client, and forgets the others."""
    with ctx.session() as s:
        row = s.scalar(select(SocialConnection).where(
            SocialConnection.id == connection_id, SocialConnection.user_id == ctx.user_id,
            SocialConnection.credential_id.is_not(None), SocialConnection.expires_at > _now()).with_for_update())
        if row is None:
            raise ApiError(404, "not_found", CLOSED)
        clients.load(s, ctx, row.client_id)
        found = [base.Found(**f | {"tokens": base.Tokens(**f["tokens"])})
                 for f in json.loads(credentials.reveal(s.get(Credential, row.credential_id)))]
        chosen = [f for f in found if (f.platform, f.external_id) in wanted]
        if len(chosen) != len(wanted):
            raise ApiError(404, "not_found", "This account was not offered.")
        for f in chosen:
            _connect(s, ctx, row.client_id, f)
        s.delete(row)  # and with it the secrets of the others
        return row.client_id


def _connect(s: TenantSession, ctx: Context, client_id: uuid.UUID, f: base.Found) -> None:
    old = list(s.scalars(select(SocialAccount).where(
        SocialAccount.platform == f.platform, SocialAccount.external_id == f.external_id).with_for_update()))
    if any(a.client_id != client_id and a.status != "disconnected" for a in old):
        raise ApiError(409, "already_connected", f"“{f.name}” is connected to another client. Disconnect it there first.")
    row = next((a for a in old if a.client_id == client_id), None)
    saved = credentials.add(s, "social", f.platform, json.dumps(asdict(f.tokens)))
    if row is None:
        row = SocialAccount(id=uuid.uuid4(), client_id=client_id, platform=f.platform, external_id=f.external_id)
        s.add(row)
    before, row.credential_id = row.credential_id, saved.id
    row.display_name, row.status, row.last_error, row.warned_at = f.name, "connected", None, None
    row.expires_at, row.connected_by, row.connected_at = base.when(f.expires_at), ctx.user_id, _now()
    row.last_checked_at, row.next_check_at = _now(), _now() + CHECK_EVERY
    s.flush()
    if before:
        s.execute(delete(Credential).where(Credential.id == before))
    notifications.over(s, _broken(row))
    record(s, ctx, "account.connected", "social_account", row.id, client_id=client_id, platform=f.platform, name=f.name)


def disconnect(ctx: Context, account_id: uuid.UUID) -> None:
    """Our copy of the permission is deleted. The platform is not asked to withdraw it, because that would also cut off
    other clients whose accounts the same login manages."""
    with ctx.session() as s:
        row = s.scalar(select(SocialAccount).where(
            SocialAccount.id == account_id, SocialAccount.client_id.in_(clients.visible_ids(ctx)),
            SocialAccount.status != "disconnected").with_for_update())
        if row is None:
            raise ApiError(404, "not_found", "This account was not found.")
        gone, row.credential_id, row.status = row.credential_id, None, "disconnected"
        s.flush()
        s.execute(delete(Credential).where(Credential.id == gone))
        notifications.over(s, _broken(row))
        record(s, ctx, "account.disconnected", "social_account", row.id, client_id=row.client_id, platform=row.platform,
               name=row.display_name)


def give_back(org_id: uuid.UUID) -> None:
    """The workspace is about to be erased: withdraws every permission at its platform, and deletes our copy. Raises
    base.Unavailable when a platform can't be asked now."""
    with tenant_session(org_id) as s:
        rows = [(a.id, a.platform, json.loads(credentials.reveal(s.get(Credential, a.credential_id))))
                for a in s.scalars(select(SocialAccount).where(SocialAccount.credential_id.is_not(None)))]
    for account_id, platform, saved in rows:
        platforms.of(platform).revoke(base.Tokens(**saved))
        with tenant_session(org_id) as s:
            row = s.get(SocialAccount, account_id)
            gone, row.credential_id, row.status = row.credential_id, None, "disconnected"
            s.flush()
            s.execute(delete(Credential).where(Credential.id == gone))


# ---------------------------------------------------------------- staying connected
def tokens(org_id: uuid.UUID, account_id: uuid.UUID) -> tuple[SocialAccount, base.Tokens]:
    """The account with tokens that work for some minutes. Raises base.PlatformError.

    The row stays locked during a refresh: TikTok replaces the refresh token, so two at the same time would lock us out.
    """
    try:
        with tenant_session(org_id) as s:
            row = s.scalar(select(SocialAccount).where(SocialAccount.id == account_id).with_for_update())
            if row is None or row.status != "connected":
                raise base.NeedsReconnect("This account is not connected.")
            saved = s.get(Credential, row.credential_id)
            now = base.Tokens(**json.loads(credentials.reveal(saved)))
            if not now.fresh():
                now, expires = platforms.of(row.platform).refresh(now)
                credentials.replace(saved, json.dumps(asdict(now)))
                row.expires_at = base.when(expires) or row.expires_at
            return row, now
    except base.NeedsReconnect as e:
        lost(org_id, account_id, str(e))
        raise


def lost(org_id: uuid.UUID, account_id: uuid.UUID, why: str) -> None:
    """The permission is gone. People who can connect it again are told, once."""
    with tenant_session(org_id) as s:
        row = s.scalar(select(SocialAccount).where(SocialAccount.id == account_id, SocialAccount.status == "connected")
                       .with_for_update())
        if row:
            row.status, row.last_error, row.last_checked_at = "needs_reconnect", why, _now()
            _tell(s, row, f"{_name(row)} has to be connected again", why)


def _name(row: SocialAccount) -> str:
    return f"{platforms.LABELS[row.platform]} “{row.display_name}”"


def _broken(row: SocialAccount) -> str:
    return f"account:{row.id}"


def _tell(s: TenantSession, row: SocialAccount, words: str, excerpt: str) -> None:
    notifications.forget(s, _broken(row))  # an older one, that somebody has already seen
    notifications.tell(s, None, _broken(row), row.client_id, words, f"clients/{row.client_id}/accounts",
                       ("account_broken", "accounts.connect"), excerpt=excerpt)


def check(org_id: uuid.UUID, account_id: uuid.UUID) -> None:
    """Ask the platform whether we may still post there."""
    try:
        row, now = tokens(org_id, account_id)
        health = platforms.of(row.platform).check(row.platform, row.external_id, now)
    except base.NeedsReconnect as e:
        lost(org_id, account_id, str(e))
        return
    except base.PlatformError as e:  # says nothing about the permission
        log.warning("social account %s could not be checked: %s", account_id, e)
        with tenant_session(org_id) as s:
            row = s.get(SocialAccount, account_id)
            row.last_error, row.next_check_at = str(e), _now() + CHECK_AGAIN
        return
    with tenant_session(org_id) as s:
        row = s.scalar(select(SocialAccount).where(SocialAccount.id == account_id, SocialAccount.status == "connected")
                       .with_for_update())
        if row is None:
            return
        row.display_name, row.last_error = health.name, None
        row.last_checked_at, row.next_check_at = _now(), _now() + CHECK_EVERY
        row.expires_at = health.expires_at or row.expires_at
        if row.expires_at and row.expires_at < _now() + WARN_BEFORE and not row.warned_at:
            row.warned_at = _now()
            _tell(s, row, f"Connect {_name(row)} again before {row.expires_at:%-d %B}",
                  "The permission ends on that day. After it, nothing can be posted there.")
        elif row.expires_at and row.expires_at >= _now() + WARN_BEFORE:
            row.warned_at = None


def load(ctx: Context, account_id: uuid.UUID) -> SocialAccount:
    with ctx.session() as s:
        row = s.scalar(select(SocialAccount).where(
            SocialAccount.id == account_id, SocialAccount.client_id.in_(clients.visible_ids(ctx)),
            SocialAccount.status != "disconnected"))
    if row is None:
        raise ApiError(404, "not_found", "This account was not found.")
    return row


def check_now(ctx: Context, account_id: uuid.UUID) -> SocialAccount:
    row = load(ctx, account_id)
    rate_limit.hit("social-check", str(account_id), 10, 600)
    if row.status == "connected":
        check(ctx.org_id, account_id)
    return load(ctx, account_id)


def check_due() -> None:
    """For the courier."""
    for org_id in workspaces_from("system_orgs_with_accounts_to_check"):
        while True:
            with tenant_session(org_id) as s:
                row = s.scalar(select(SocialAccount).where(
                    SocialAccount.status == "connected", SocialAccount.next_check_at <= _now())
                    .order_by(SocialAccount.next_check_at).limit(1).with_for_update(skip_locked=True))
                if row is None:
                    break
                row.next_check_at = _now() + CHECK_AGAIN  # nobody else takes it meanwhile
            check(org_id, row.id)


def forget_old() -> None:
    """Sign-ins that nobody finished, with what the platform gave."""
    for org_id in workspaces_from("system_orgs_with_old_connections"):
        with tenant_session(org_id) as s:
            s.execute(delete(SocialConnection).where(SocialConnection.expires_at <= _now()))
