"""AI providers for the hosted edition: a fixed list with fixed addresses.

People choose a provider and give its key. They can never type an address, so the server can't be sent to an internal
machine and a key can't be sent to a stranger's. AI servers of the operator's own, such as Ollama on their Mac, are on
the list when the operator names them in LOCAL_AI. They need no key.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession, tenant_session
from app.modules.ai_gateway.models import AiRun
from app.modules.audit.service import record
from app.modules.billing.service import month_start
from app.modules.credentials import service as credentials
from app.modules.credentials.models import Credential
from app.modules.workspaces.models import Organization
from app.services import llm

log = logging.getLogger(__name__)
PROVIDERS = {k: p for k, p in llm.PROVIDERS.items() if not p.get("local")}
REFUSED = {400, 401, 403}


def providers() -> dict[str, dict]:
    own = {k: {**llm.PROVIDERS[k], "url": url} for k, url in get_settings().local_ai_urls.items()}
    return {**own, **PROVIDERS}


def _provider(name: str) -> dict:
    if (found := providers().get(name)) is None:
        raise ApiError(404, "not_found", "This AI provider is not available.")
    return found


def _check(name: str, key: str) -> list[str]:
    """Ask the provider, so that a wrong key is found now and not in the middle of someone's video."""
    provider = _provider(name)
    try:
        if name == "openrouter":  # its model list is public and would accept any key
            httpx.get(f"{provider['url']}/key", headers={"Authorization": f"Bearer {key}"}, timeout=15).raise_for_status()
        return llm.list_models(name, provider["url"], key)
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
    if _provider(provider).get("local"):
        raise ApiError(409, "wrong_state", "This provider needs no key.")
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
        ai = org.settings.get("ai") or {}
        if ai.get("provider") == provider:  # the budget stays
            ai = {k: v for k, v in ai.items() if k == "monthly_tokens"}
        elif (ai.get("fallback") or {}).get("provider") == provider:
            ai = {k: v for k, v in ai.items() if k != "fallback"}
        org.settings = {**org.settings, "ai": ai}
        record(s, ctx, "ai_key.removed", "credential", gone, provider=provider)


def models(ctx: Context, provider: str) -> list[str]:
    """The models this workspace's key can use, asked from the provider."""
    if _provider(provider).get("local"):
        return _check(provider, "")
    with ctx.session() as s:
        saved = s.scalar(_keys().where(Credential.provider == provider))
    if saved is None:
        raise ApiError(409, "wrong_state", "Add a key for this provider first.")
    return _check(provider, credentials.reveal(saved))


# ---------------------------------------------------------------- what the clipping engine uses
def _saved(s: TenantSession) -> dict:
    """{"provider", "model", "fallback": {"provider", "model"}, "monthly_tokens"}. Without a provider, titles and hooks
    are made without AI."""
    return s.scalar(select(Organization.settings)).get("ai") or {}


def choice(ctx: Context) -> dict:
    with ctx.session() as s:
        return _saved(s)


def _available(ctx: Context, provider: str, model: str, field: str) -> dict:
    if model not in models(ctx, provider):
        raise ApiError(422, "invalid", "This model is not available with your key.", fields={field: "not available"})
    return {"provider": provider, "model": model}


def choose(ctx: Context, provider: str | None, model: str | None, fallback: tuple[str, str] | None = None,
           monthly_tokens: int | None = None) -> dict:
    ai: dict = {}
    if provider:
        ai = _available(ctx, provider, model, "model")
        if fallback:
            ai["fallback"] = _available(ctx, *fallback, "fallback.model")
    if monthly_tokens is not None:
        ai["monthly_tokens"] = monthly_tokens
    with ctx.session() as s:
        org = s.scalar(select(Organization).with_for_update())
        org.settings = {**org.settings, "ai": ai}
        record(s, ctx, "ai_model.chosen", "organization", ctx.org_id, provider=provider, model=model,
               fallback=ai.get("fallback"), monthly_tokens=monthly_tokens)
    return ai


def preferences(s: TenantSession) -> dict:
    """In the engine's names, with the keys in the clear: for the worker only."""
    ai, known = _saved(s), providers()
    if ai.get("provider") not in known:  # none, or the operator took it off the list
        return {}
    keys = {c.provider: credentials.reveal(c) for c in s.scalars(
        _keys().where(Credential.provider.in_([ai["provider"], (ai.get("fallback") or ai)["provider"]])))}
    ready = {p for p in known if p in keys or known[p].get("local")}
    if ai["provider"] not in ready:
        return {}
    fallback = ai.get("fallback")
    if fallback:
        fallback = {**fallback, "url": known[fallback["provider"]]["url"]} if fallback["provider"] in ready else None
    return {"llm_provider": ai["provider"], "llm_model": ai["model"], "llm_base_url": known[ai["provider"]]["url"],
            "llm_rank": True, "llm_keys": keys, "llm_key_urls": {p: known[p]["url"] for p in keys},
            "llm_fallback": fallback}


# ---------------------------------------------------------------- the budget and the log
_tokens = func.coalesce(func.sum(func.coalesce(AiRun.input_tokens, 0) + func.coalesce(AiRun.output_tokens, 0)), 0)


class Ledger:
    """The engine's AiPort for one job. The budget is checked before each request, and jobs run side by side, so the last
    requests of a month can go a little over it."""

    def __init__(self, org_id: uuid.UUID, client_id: uuid.UUID | None, job_id: uuid.UUID | None = None):
        self.org_id, self.client_id, self.job_id = org_id, client_id, job_id

    def refusal(self) -> str | None:
        with tenant_session(self.org_id) as s:
            limit = _saved(s).get("monthly_tokens")
            if limit is None or s.scalar(select(_tokens).where(AiRun.created_at >= month_start(s))) < limit:
                return None
        return "This month's AI budget is used up. It starts again next month, or raise it in Settings, AI"

    def record(self, run: llm.Run) -> None:
        try:
            with tenant_session(self.org_id) as s:
                s.add(AiRun(client_id=self.client_id, job_id=self.job_id, purpose=run.purpose,
                            prompt_version=run.prompt_version, provider=run.provider, model=run.model,
                            outcome=run.outcome, input_tokens=run.tokens_in, output_tokens=run.tokens_out,
                            cost_micros=run.cost_micros, ms=run.ms))
        except SQLAlchemyError:  # the answer is paid for and good: don't lose it over the log
            log.exception("could not record an AI run")


@dataclass(frozen=True)
class Used:
    month_start: datetime
    monthly_tokens: int | None
    tokens: int
    requests: int
    failed: int
    cost_micros: int
    unpriced: int  # requests that used tokens at a price we don't know


def usage(ctx: Context) -> Used:
    with ctx.session() as s:
        start = month_start(s)
        has_tokens = AiRun.input_tokens.is_not(None)
        row = s.execute(select(
            _tokens, func.count(), func.count().filter(AiRun.outcome != "ok"),
            func.coalesce(func.sum(AiRun.cost_micros), 0),
            func.count().filter(has_tokens, AiRun.cost_micros.is_(None))).where(AiRun.created_at >= start)).one()
        return Used(start, _saved(s).get("monthly_tokens"), *map(int, row))


def runs(ctx: Context, limit: int, before: int | None) -> list[AiRun]:
    q = select(AiRun).order_by(AiRun.id.desc()).limit(limit)
    if before is not None:
        q = q.where(AiRun.id < before)
    with ctx.session() as s:
        return list(s.scalars(q))
