"""AI providers for the hosted edition: a fixed list with fixed addresses.

People choose a provider and give its key. They can never type an address, so the server can't be sent to an internal
machine and a key can't be sent to a stranger's. Local AI servers exist only in the local edition.
"""
from __future__ import annotations

import httpx
from sqlalchemy import delete, select

from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.audit.service import record
from app.modules.credentials import service as credentials
from app.modules.credentials.models import Credential
from app.modules.workspaces.models import Organization
from app.services import llm

PROVIDERS = {k: p for k, p in llm.PROVIDERS.items() if not p.get("local")}
REFUSED = {400, 401, 403}


def _provider(name: str) -> dict:
    if name not in PROVIDERS:
        raise ApiError(404, "not_found", "This AI provider is not available.")
    return PROVIDERS[name]


def _check(name: str, key: str) -> list[str]:
    """Ask the provider, so that a wrong key is found now and not in the middle of someone's video."""
    provider = _provider(name)
    try:
        if name == "openrouter":  # its model list is public and would accept any key
            httpx.get(f"{provider['url']}/key", headers={"Authorization": f"Bearer {key}"}, timeout=15).raise_for_status()
        return llm.list_models(name, "", key)
    except (llm.LLMError, httpx.HTTPError) as e:
        cause = e.__cause__ if isinstance(e, llm.LLMError) else e
        if isinstance(cause, httpx.HTTPStatusError) and cause.response.status_code in REFUSED:
            raise ApiError(422, "key_refused", f"{provider['label']} did not accept this key.",
                           fields={"key": "not accepted"}) from None
        raise ApiError(502, "upstream_failed", f"{provider['label']} could not be reached. Try again later.") from None


def _keys():
    return select(Credential).where(Credential.purpose == "ai")


def keys(ctx: Context) -> dict[str, Credential]:
    with ctx.session() as s:
        return {c.provider: c for c in s.scalars(_keys())}


def set_key(ctx: Context, provider: str, key: str) -> Credential:
    _check(provider, key)
    with ctx.session() as s:
        s.execute(delete(Credential).where(Credential.purpose == "ai", Credential.provider == provider))
        saved = credentials.add(s, "ai", provider, key, hint=key[-4:])
        record(s, ctx, "ai_key.saved", "credential", saved.id, provider=provider)
        return saved


def remove_key(ctx: Context, provider: str) -> None:
    with ctx.session() as s:
        gone = s.scalar(delete(Credential).where(Credential.purpose == "ai", Credential.provider == provider)
                        .returning(Credential.id))
        if gone is None:
            raise ApiError(404, "not_found", "There is no key for this provider.")
        org = s.scalar(select(Organization).with_for_update())
        if (org.settings.get("ai") or {}).get("provider") == provider:
            org.settings = {k: v for k, v in org.settings.items() if k != "ai"}
        record(s, ctx, "ai_key.removed", "credential", gone, provider=provider)


def models(ctx: Context, provider: str) -> list[str]:
    """The models this workspace's key can use, asked from the provider."""
    _provider(provider)
    with ctx.session() as s:
        saved = s.scalar(_keys().where(Credential.provider == provider))
    if saved is None:
        raise ApiError(409, "wrong_state", "Add a key for this provider first.")
    return _check(provider, credentials.reveal(saved))


# ---------------------------------------------------------------- what the clipping engine uses
def choice(ctx: Context) -> dict | None:
    """{"provider", "model"}, or None: then titles and hooks are made without AI."""
    with ctx.session() as s:
        return s.scalar(select(Organization.settings)).get("ai")


def choose(ctx: Context, provider: str | None, model: str | None) -> dict | None:
    ai = None
    if provider:
        if model not in models(ctx, provider):
            raise ApiError(422, "invalid", "This model is not available with your key.", fields={"model": "not available"})
        ai = {"provider": provider, "model": model}
    with ctx.session() as s:
        org = s.scalar(select(Organization).with_for_update())
        org.settings = {k: v for k, v in org.settings.items() if k != "ai"} | ({"ai": ai} if ai else {})
        record(s, ctx, "ai_model.chosen", "organization", ctx.org_id, provider=provider, model=model)
    return ai


def preferences(s: TenantSession) -> dict:
    """In the engine's names, with the key in the clear: for the worker only."""
    ai = s.scalar(select(Organization.settings)).get("ai")
    saved = ai and s.scalar(_keys().where(Credential.provider == ai["provider"]))
    if not saved:
        return {}
    url = PROVIDERS[ai["provider"]]["url"]
    return {"llm_provider": ai["provider"], "llm_model": ai["model"], "llm_base_url": url,
            "llm_keys": {ai["provider"]: credentials.reveal(saved)}, "llm_key_urls": {ai["provider"]: url}}
