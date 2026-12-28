"""Brand kits: how a client's clips look and how the AI writes for them. Each render notes the kit version it used."""
from __future__ import annotations

import struct
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core import storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.audit.service import record
from app.modules.brands.models import Brand
from app.modules.clients import service as clients
from app.modules.production import jobs
from app.modules.production.models import Job

MAX_LOGO = 2 * storage.MB
NAME_TAKEN = ApiError(409, "name_taken", "This client already has a brand with this name.", fields={"name": "taken"})


def load(s: TenantSession, ctx: Context, brand_id: uuid.UUID, lock: bool = False) -> Brand:
    q = select(Brand).where(Brand.id == brand_id, Brand.client_id.in_(clients.visible_ids(ctx)))
    brand = s.scalar(q.with_for_update() if lock else q)
    if brand is None:
        raise ApiError(404, "not_found", "This brand was not found.")
    return brand


def listing(ctx: Context, client_id: uuid.UUID) -> list[Brand]:
    with ctx.session() as s:
        clients.load(s, ctx, client_id)
        return list(s.scalars(select(Brand).where(Brand.client_id == client_id).order_by(Brand.name)))


def get(ctx: Context, brand_id: uuid.UUID) -> Brand:
    with ctx.session() as s:
        return load(s, ctx, brand_id)


def create(ctx: Context, client_id: uuid.UUID, values: dict) -> Brand:
    try:
        with ctx.session() as s:
            clients.load(s, ctx, client_id)
            brand = Brand(client_id=client_id, **values)
            s.add(brand)
            s.flush()
            record(s, ctx, "brand.created", "brand", brand.id, client_id=client_id, name=brand.name)
            return brand
    except IntegrityError:
        raise NAME_TAKEN from None


def _touch(brand: Brand, base_version: int | None = None) -> None:
    if base_version is not None and base_version != brand.kit_version:
        raise ApiError(409, "version_changed", "Someone else changed this brand in the meantime. Reload it first.")
    brand.kit_version += 1
    brand.updated_at = datetime.now(UTC)


def change(ctx: Context, brand_id: uuid.UUID, base_version: int, values: dict) -> Brand:
    try:
        with ctx.session() as s:
            brand = load(s, ctx, brand_id, lock=True)
            _touch(brand, base_version)
            for k, v in values.items():
                setattr(brand, k, v)
            s.flush()
            record(s, ctx, "brand.changed", "brand", brand.id, client_id=brand.client_id, **values)
            return brand
    except IntegrityError:
        raise NAME_TAKEN from None


def _check_png(data: bytes) -> None:
    """Reads the header only. The picture itself is opened by the worker, not by the web server."""
    if len(data) > MAX_LOGO:
        raise ApiError(413, "too_large", "Logos can be up to 2 MB.")
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ApiError(415, "unsupported_type", "Use a PNG picture for the logo.")
    width, height = struct.unpack(">II", data[16:24])
    if not (16 <= width <= 4000 and 16 <= height <= 4000):
        raise ApiError(422, "invalid", "The logo must be between 16 and 4000 pixels wide and high.")


def set_logo(ctx: Context, brand_id: uuid.UUID, data: bytes) -> Brand:
    client_id = get(ctx, brand_id).client_id
    _check_png(data)
    key = storage.new_key(ctx.org_id, client_id, "logo", ".png")
    storage.put_bytes(key, data, "image/png")
    try:
        return _save_logo(ctx, brand_id, key)
    except BaseException:
        storage.delete(key)
        raise


def remove_logo(ctx: Context, brand_id: uuid.UUID) -> Brand:
    return _save_logo(ctx, brand_id, None)


def _save_logo(ctx: Context, brand_id: uuid.UUID, key: str | None) -> Brand:
    with ctx.session() as s:
        brand = load(s, ctx, brand_id, lock=True)
        _touch(brand)
        brand.logo_key = key  # the database notes the old file in unused_files
        record(s, ctx, "brand.logo_changed" if key else "brand.logo_removed", "brand", brand.id,
               client_id=brand.client_id)
        return brand


# ---------------------------------------------------------------- what it looks like
def preview_jobs(ctx: Context, found: list[Brand]) -> dict[uuid.UUID, Job]:
    waiting = [b.id for b in found if b.preview_version != b.kit_version]
    if not waiting:
        return {}
    with ctx.session() as s:
        return jobs.latest(s, waiting)


def request_preview(ctx: Context, brand_id: uuid.UUID) -> Brand:
    """Have the current kit drawn. Asking again while that is under way changes nothing."""
    with ctx.session() as s:
        brand = load(s, ctx, brand_id, lock=True)
        # A job that is already running may have read the kit before the last change, so the next version gets its own
        if brand.preview_version != brand.kit_version:
            key = f"preview:{brand.id}:{brand.kit_version}"
            last = jobs.latest(s, [brand.id]).get(brand.id)
            if last and last.idempotency_key == key and last.status in ("failed", "cancelled"):
                key += f":{uuid.uuid4()}"
            jobs.enqueue(s, "preview", brand.client_id, brand.id, key=key)
        return brand


# ---------------------------------------------------------------- for the worker
def preferences(brand: Brand) -> dict:
    """The kit and the voice in the engine's names."""
    kit, voice = brand.kit, brand.voice
    out = {k: kit[k] for k in ("watermark", "beat_volume", "default_hashtags") if kit.get(k) is not None}
    out["brand"] = {k: v for k, v in (kit.get("colors") or {}).items() if v}
    notes = [f"{label}: {voice[k]}" for k, label in (("tone", "Tone"), ("audience", "Audience"),
                                                     ("language", "Write in this language")) if voice.get(k)]
    if voice.get("avoid"):
        notes.append(f"Never use these words: {', '.join(voice['avoid'])}")
    if notes:
        out["brand_notes"] = "\n".join(notes)
    return out
