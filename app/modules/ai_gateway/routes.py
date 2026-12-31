from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.core.context import Context
from app.modules.ai_gateway import service
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input

router = APIRouter(prefix="/orgs/{org_id}/ai", tags=["ai"])
ManageOrg = Annotated[Context, Depends(require("org.manage"))]


class KeyOut(BaseModel):
    hint: str
    created_at: datetime


class ProviderOut(BaseModel):
    id: str
    label: str
    local: bool  # belongs to whoever runs this server, and needs no key
    key_url: str
    key: KeyOut | None


class ProviderList(BaseModel):
    items: list[ProviderOut]


def _printable(v: SecretStr) -> SecretStr:
    if not re.fullmatch(r"[\x21-\x7e]+", v.get_secret_value()):
        raise ValueError("must not contain spaces or line breaks")
    return v


class NewKey(Input):
    key: Annotated[SecretStr, Field(min_length=12, max_length=500), AfterValidator(_printable)]


class ModelList(BaseModel):
    items: list[str]


ModelName = Annotated[str, Field(min_length=1, max_length=200)]


class AiModel(Input):
    provider: str
    model: ModelName


class AiChoice(Input):
    """Provider and model, or neither for "without AI". The backup is asked when the first one can't answer."""
    provider: str | None = None
    model: ModelName | None = None
    fallback: AiModel | None = None
    monthly_tokens: Annotated[int, Field(ge=0, le=10**12)] | None = None

    @model_validator(mode="after")
    def _both(self) -> AiChoice:
        if (self.provider is None) != (self.model is None):
            raise ValueError("choose a provider and a model")
        if self.fallback and (self.fallback.provider, self.fallback.model) == (self.provider, self.model):
            raise ValueError("the backup must be another model")
        return self


class AiUsage(BaseModel):
    """This month, in the workspace's time zone."""
    model_config = ConfigDict(from_attributes=True)
    month_start: datetime
    monthly_tokens: int | None
    tokens: int
    requests: int
    failed: int
    cost_micros: int = Field(description="Millionths of a US dollar, at list prices")
    unpriced: int = Field(description="Requests that are not in the cost, because their price is not known")


class AiRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    client_id: uuid.UUID | None
    purpose: str
    prompt_version: str
    provider: str
    model: str
    outcome: str
    input_tokens: int | None
    output_tokens: int | None
    cost_micros: int | None
    ms: int
    created_at: datetime


class AiRunPage(BaseModel):
    items: list[AiRunOut]
    next_cursor: int | None


def _out(name: str, saved) -> ProviderOut:
    p = service.providers()[name]
    return ProviderOut(id=name, label=p["label"], local=bool(p.get("local")), key_url=p.get("key_url", ""),
                       key=KeyOut(hint=saved.hint, created_at=saved.created_at) if saved else None)


@router.get("/providers")
def list_providers(ctx: ManageOrg) -> ProviderList:
    keys = service.keys(ctx)
    return ProviderList(items=[_out(name, keys.get(name)) for name in service.providers()])


@router.put("/providers/{provider}/key")
def set_key(provider: str, body: NewKey, ctx: ManageOrg) -> ProviderOut:
    return _out(provider, service.set_key(ctx, provider, body.key.get_secret_value()))


@router.delete("/providers/{provider}/key", status_code=204)
def remove_key(provider: str, ctx: ManageOrg) -> None:
    service.remove_key(ctx, provider)


@router.get("/providers/{provider}/models")
def list_models(provider: str, ctx: ManageOrg) -> ModelList:
    return ModelList(items=service.models(ctx, provider))


@router.get("/choice")
def get_choice(ctx: ManageOrg) -> AiChoice:
    return AiChoice(**service.choice(ctx))


@router.put("/choice")
def choose(body: AiChoice, ctx: ManageOrg) -> AiChoice:
    """What writes titles, hooks and descriptions, and how much it may use in a month."""
    backup = (body.fallback.provider, body.fallback.model) if body.fallback else None
    return AiChoice(**service.choose(ctx, body.provider, body.model, backup, body.monthly_tokens))


@router.get("/usage")
def get_usage(ctx: ManageOrg) -> AiUsage:
    return AiUsage.model_validate(service.usage(ctx))


@router.get("/runs")
def list_runs(ctx: ManageOrg, cursor: int | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50) -> AiRunPage:
    """Every request to an AI model, the newest first."""
    rows = service.runs(ctx, limit + 1, cursor)
    page = rows[:limit]
    return AiRunPage(items=[AiRunOut.model_validate(r) for r in page],
                     next_cursor=page[-1].id if len(rows) > limit else None)
