from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends

from app.core import storage
from app.core.context import Context
from app.modules.brands import service
from app.modules.brands.schemas import BrandList, BrandOut, BrandPatch, Kit, NewBrand, Voice
from app.modules.workspaces.deps import require

router = APIRouter(prefix="/orgs/{org_id}", tags=["brands"])
See = Annotated[Context, Depends(require("sources.create", "review.internal"))]
Manage = Annotated[Context, Depends(require("brands.manage"))]


def _out(b) -> BrandOut:
    return BrandOut(id=b.id, client_id=b.client_id, name=b.name, kit=Kit(**b.kit), voice=Voice(**b.voice),
                    kit_version=b.kit_version, logo_url=b.logo_key and storage.link(b.logo_key, "image/png"),
                    updated_at=b.updated_at)


@router.get("/clients/{client_id}/brands")
def list_brands(client_id: uuid.UUID, ctx: See) -> BrandList:
    return BrandList(items=[_out(b) for b in service.listing(ctx, client_id)])


@router.post("/clients/{client_id}/brands", status_code=201)
def create_brand(client_id: uuid.UUID, body: NewBrand, ctx: Manage) -> BrandOut:
    return _out(service.create(ctx, client_id, body.model_dump()))


@router.get("/brands/{brand_id}")
def get_brand(brand_id: uuid.UUID, ctx: See) -> BrandOut:
    return _out(service.get(ctx, brand_id))


@router.patch("/brands/{brand_id}")
def change_brand(brand_id: uuid.UUID, body: BrandPatch, ctx: Manage) -> BrandOut:
    return _out(service.change(ctx, brand_id, body.base_version, body.model_dump(exclude={"base_version"},
                                                                                 exclude_none=True)))


@router.put("/brands/{brand_id}/logo")
def set_logo(brand_id: uuid.UUID, picture: Annotated[bytes, Body(media_type="image/png")], ctx: Manage) -> BrandOut:
    return _out(service.set_logo(ctx, brand_id, picture))


@router.delete("/brands/{brand_id}/logo")
def remove_logo(brand_id: uuid.UUID, ctx: Manage) -> BrandOut:
    return _out(service.remove_logo(ctx, brand_id))
