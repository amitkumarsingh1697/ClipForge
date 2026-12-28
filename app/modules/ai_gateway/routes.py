from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import AfterValidator, BaseModel, Field, SecretStr

from app.core.context import Context
from app.modules.ai_gateway import service
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input

router = APIRouter(prefix="/orgs/{org_id}/ai/providers", tags=["ai"])
ManageOrg = Annotated[Context, Depends(require("org.manage"))]


class KeyOut(BaseModel):
    hint: str
    created_at: datetime


class ProviderOut(BaseModel):
    id: str
    label: str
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


def _out(name: str, saved) -> ProviderOut:
    p = service.PROVIDERS[name]
    return ProviderOut(id=name, label=p["label"], key_url=p["key_url"],
                       key=KeyOut(hint=saved.hint, created_at=saved.created_at) if saved else None)


@router.get("")
def list_providers(ctx: ManageOrg) -> ProviderList:
    keys = service.keys(ctx)
    return ProviderList(items=[_out(name, keys.get(name)) for name in service.PROVIDERS])


@router.put("/{provider}/key")
def set_key(provider: str, body: NewKey, ctx: ManageOrg) -> ProviderOut:
    return _out(provider, service.set_key(ctx, provider, body.key.get_secret_value()))


@router.delete("/{provider}/key", status_code=204)
def remove_key(provider: str, ctx: ManageOrg) -> None:
    service.remove_key(ctx, provider)


@router.get("/{provider}/models")
def list_models(provider: str, ctx: ManageOrg) -> ModelList:
    return ModelList(items=service.models(ctx, provider))
