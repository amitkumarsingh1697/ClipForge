"""Large files, sent in parts from the browser to storage.

If the connection drops, the browser asks which parts have arrived and sends the others. Whether the file really is a
video is found out by the worker that opens it: the web server never touches the content.
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import PurePath

from botocore.exceptions import ClientError
from sqlalchemy import select

from app.config import get_settings
from app.core import rate_limit, storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.audit.service import record
from app.modules.billing import service as billing
from app.modules.clients import service as clients
from app.modules.uploads.models import Upload

log = logging.getLogger(__name__)
EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
KEEP_OPEN = timedelta(days=7)


def _load(s: TenantSession, ctx: Context, upload_id: uuid.UUID, lock: bool = False) -> Upload:
    q = select(Upload).where(Upload.id == upload_id, Upload.client_id.in_(clients.visible_ids(ctx)))
    upload = s.scalar(q.with_for_update() if lock else q)
    if upload is None:
        raise ApiError(404, "not_found", "This upload was not found.")
    return upload


def _must_be_open(upload: Upload) -> None:
    if upload.status != "open" or upload.expires_at < datetime.now(UTC):
        raise ApiError(409, "wrong_state", "This upload is finished or has expired.")


def start(ctx: Context, client_id: uuid.UUID, name: str, size: int) -> Upload:
    ext, limit = PurePath(name).suffix.lower(), get_settings().hosted_max_upload_gb
    if ext not in EXTENSIONS:
        raise ApiError(415, "unsupported_type", f"Use one of these file types: {', '.join(sorted(EXTENSIONS))}")
    if size > limit * 1024 ** 3:
        raise ApiError(413, "too_large", f"Files can be up to {limit} GB.")
    rate_limit.hit("uploads", str(ctx.org_id), 1000, 24 * 3600)
    with ctx.session() as s:
        clients.load(s, ctx, client_id)
        billing.need(s, "storage_gb", size / billing.GB)
    key = storage.new_key(ctx.org_id, client_id, "source", ext)
    storage_id = storage.start_parts(key)
    try:
        with ctx.session() as s:
            billing.need(s, "storage_gb", size / billing.GB)  # again: another upload may have started since
            clients.load(s, ctx, client_id)
            upload = Upload(client_id=client_id, name=name, object_key=key, storage_id=storage_id, bytes=size,
                            part_bytes=storage.part_size(size), created_by=ctx.user_id,
                            expires_at=datetime.now(UTC) + KEEP_OPEN)
            s.add(upload)
            s.flush()
            return upload
    except BaseException:
        storage.drop_parts(key, storage_id)
        raise


def status(ctx: Context, upload_id: uuid.UUID) -> tuple[Upload, list[int]]:
    """The upload, and the numbers of the parts that arrived in full."""
    with ctx.session() as s:
        upload = _load(s, ctx, upload_id)
    if upload.status != "open":
        return upload, list(range(1, upload.part_count + 1))
    try:
        parts = storage.stored_parts(upload.object_key, upload.storage_id)
    except ClientError as e:
        if e.response["Error"]["Code"] != "NoSuchUpload":
            raise
        parts = []
    return upload, [p["PartNumber"] for p in parts if p["Size"] == upload.size_of(p["PartNumber"])]


def sign(ctx: Context, upload_id: uuid.UUID, numbers: list[int]) -> dict[int, str]:
    with ctx.session() as s:
        upload = _load(s, ctx, upload_id)
    _must_be_open(upload)
    if not all(1 <= n <= upload.part_count for n in numbers):
        raise ApiError(422, "invalid", f"This upload has parts 1 to {upload.part_count}.")
    return {n: storage.sign_part(upload.object_key, upload.storage_id, n, upload.size_of(n)) for n in numbers}


def _join(upload: Upload) -> None:
    try:
        parts = storage.stored_parts(upload.object_key, upload.storage_id)
        good = {p["PartNumber"] for p in parts if p["Size"] == upload.size_of(p["PartNumber"])}
        if missing := [n for n in range(1, upload.part_count + 1) if n not in good]:
            raise ApiError(409, "parts_missing", f"{len(missing)} of {upload.part_count} parts have not arrived yet.")
        storage.join_parts(upload.object_key, upload.storage_id, parts)
    except ClientError as e:
        if e.response["Error"]["Code"] != "NoSuchUpload":
            raise
        if storage.size(upload.object_key) != upload.bytes:  # otherwise the same request just finished it
            raise ApiError(409, "wrong_state", "This upload has expired. Please start again.") from None


def complete(ctx: Context, upload_id: uuid.UUID) -> Upload:
    """Can be repeated: if the answer got lost, or the server stopped after joining, asking again finishes it."""
    with ctx.session() as s:
        upload = _load(s, ctx, upload_id)
    if upload.status != "open":
        return upload
    _must_be_open(upload)
    if storage.size(upload.object_key) != upload.bytes:
        _join(upload)  # can take a minute for a large file, so no transaction is open here
    with ctx.session() as s:
        upload = _load(s, ctx, upload_id, lock=True)
        if upload.status == "open":
            upload.status, upload.completed_at = "complete", datetime.now(UTC)
            record(s, ctx, "upload.completed", "upload", upload.id, client_id=upload.client_id, name=upload.name,
                   bytes=upload.bytes)
        return upload


def cancel(ctx: Context, upload_id: uuid.UUID) -> None:
    with ctx.session() as s:
        upload = _load(s, ctx, upload_id, lock=True)
        if upload.status != "open":
            raise ApiError(409, "wrong_state", "This upload is already finished.")
        storage.drop_parts(upload.object_key, upload.storage_id)
        s.delete(upload)


def take(s: TenantSession, ctx: Context, upload_id: uuid.UUID) -> Upload:
    """For the one who makes something of the file, in the same transaction. From then on it is theirs to clean up."""
    upload = _load(s, ctx, upload_id, lock=True)
    if upload.status != "complete":
        raise ApiError(409, "wrong_state", "This upload is not finished yet." if upload.status == "open" else
                       "This upload was already used.")
    upload.status = "used"
    return upload


def remove_expired() -> int:
    """Throw away uploads that nobody finished or used, in every workspace. Workers call this now and then."""
    removed = 0
    for org_id in workspaces_from("system_orgs_with_expired_uploads"):
        with tenant_session(org_id) as s:
            for upload in s.scalars(select(Upload).where(Upload.status != "used", Upload.expires_at < datetime.now(UTC))
                                    .limit(500).with_for_update(skip_locked=True)):
                if upload.status == "open":
                    storage.drop_parts(upload.object_key, upload.storage_id)
                s.delete(upload)  # the database notes the file of a complete one in unused_files
                removed += 1
    return removed
