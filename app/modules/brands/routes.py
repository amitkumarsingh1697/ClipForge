from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends

from app.core import storage
from app.core.context import Context
from app.modules.brands import service
from app.modules.brands.schemas import BrandList, BrandOut, BrandPatch, Kit, NewBrand, Preview, Voice
from app.modules.workspaces.deps import require

router = APIRouter(prefix="/orgs/{org_id}", tags=["brands"])
See = Annotated[Context, Depends(require("sources.create", "review.internal"))]
Manage = Annotated[Context, Depends(require("brands.manage"))]


def _preview(b, job) -> Preview:
    if b.preview_version == b.kit_version:
        status = "ready"
    elif job is None or job.status == "succeeded":
        status = "none"
    else:
        status = "failed" if job.status in ("failed", "cancelled") else "working"
    return Preview(status=status, url=b.preview_key and storage.link(b.preview_key, "image/jpeg"))


def _outs(ctx: Context, found: list) -> list[BrandOut]:
    waiting = service.preview_jobs(ctx, found)
    return [_out(b, waiting.get(b.id)) for b in found]


def _one(ctx: Context, b) -> BrandOut:
    return _outs(ctx, [b])[0]


def _out(b, job) -> BrandOut:
    return BrandOut(id=b.id, client_id=b.client_id, name=b.name, kit=Kit(**b.kit), voice=Voice(**b.voice),
                    kit_version=b.kit_version, logo_url=b.logo_key and storage.link(b.logo_key, "image/png"),
                    font_name=b.font_name,
                    preview=_preview(b, job), updated_at=b.updated_at)


@router.get("/clients/{client_id}/brands")
def list_brands(client_id: uuid.UUID, ctx: See) -> BrandList:
    return BrandList(items=_outs(ctx, service.listing(ctx, client_id)))


@router.post("/clients/{client_id}/brands", status_code=201)
def create_brand(client_id: uuid.UUID, body: NewBrand, ctx: Manage) -> BrandOut:
    return _one(ctx, service.create(ctx, client_id, body.model_dump()))


@router.get("/brands/{brand_id}")
def get_brand(brand_id: uuid.UUID, ctx: See) -> BrandOut:
    return _one(ctx, service.get(ctx, brand_id))


@router.patch("/brands/{brand_id}")
def change_brand(brand_id: uuid.UUID, body: BrandPatch, ctx: Manage) -> BrandOut:
    return _one(ctx, service.change(ctx, brand_id, body.base_version,
                                    body.model_dump(exclude={"base_version"}, exclude_none=True)))


@router.put("/brands/{brand_id}/logo")
def set_logo(brand_id: uuid.UUID, picture: Annotated[bytes, Body(media_type="image/png")], ctx: Manage) -> BrandOut:
    return _one(ctx, service.set_logo(ctx, brand_id, picture))


@router.delete("/brands/{brand_id}/logo")
def remove_logo(brand_id: uuid.UUID, ctx: Manage) -> BrandOut:
    return _one(ctx, service.remove_logo(ctx, brand_id))


@router.put("/brands/{brand_id}/font")
def set_font(brand_id: uuid.UUID, font: Annotated[bytes, Body(media_type="font/ttf")], ctx: Manage) -> BrandOut:
    """A TTF or OTF file. From then on the captions use it."""
    return _one(ctx, service.set_font(ctx, brand_id, font))


@router.delete("/brands/{brand_id}/font")
def remove_font(brand_id: uuid.UUID, ctx: Manage) -> BrandOut:
    return _one(ctx, service.remove_font(ctx, brand_id))


@router.post("/brands/{brand_id}/preview", status_code=202)
def request_preview(brand_id: uuid.UUID, ctx: See) -> BrandOut:
    """A worker draws the current kit. Ask for the brand again until the preview is ready."""
    return _one(ctx, service.request_preview(ctx, brand_id))
