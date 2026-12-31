"""Files in S3-compatible storage (AWS, Cloudflare R2, Backblaze, MinIO, ...). The bucket is private.

Browsers send and fetch videos with links that are signed here and expire. The web server never holds a video.

    python -m app.core.storage     prepares the bucket and checks that it works
"""
from __future__ import annotations

import re
import time
import uuid
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import get_settings
from app.core.errors import ApiError

LINK_S = 600
MB = 1024 * 1024
MAX_PARTS = 10_000  # a limit of S3 itself


@lru_cache
def _client(endpoint: str, region: str, key: str, secret: str):
    return boto3.client(
        "s3", endpoint_url=endpoint or None, region_name=region, aws_access_key_id=key, aws_secret_access_key=secret,
        config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=120,
                      retries={"max_attempts": 3, "mode": "standard"},
                      s3={"addressing_style": "path" if endpoint else "auto"},
                      # Newer checksums are on by default in boto3, and several S3-compatible services refuse them
                      request_checksum_calculation="when_required", response_checksum_validation="when_required"))


def configured() -> bool:
    s = get_settings()
    return bool(s.storage_bucket and s.storage_access_key and s.storage_secret_key)


def _s3():
    s = get_settings()
    if not configured():
        raise ApiError(503, "not_configured", "This server can't store files yet. Please contact its administrator.")
    return _client(s.storage_endpoint, s.storage_region, s.storage_access_key, s.storage_secret_key)


def _bucket() -> str:
    return get_settings().storage_bucket


def new_key(org_id: uuid.UUID, client_id: uuid.UUID, kind: str, ext: str) -> str:
    """Nothing a person typed is part of a key."""
    if not re.fullmatch(r"[a-z]+", kind) or not re.fullmatch(r"\.[a-z0-9]{1,5}", ext):
        raise ValueError("bad kind or extension")
    return f"org/{org_id}/client/{client_id}/{kind}/{uuid.uuid4()}{ext}"


def agency_key(org_id: uuid.UUID, kind: str) -> str:
    """For a picture that belongs to the workspace itself."""
    return f"org/{org_id}/{kind}/{uuid.uuid4()}.png"


def result_key(org_id: uuid.UUID, client_id: uuid.UUID, job_id: uuid.UUID, attempt: int, name: str) -> str:
    """Each attempt at a job has its own place, so two can't mix, and the leftovers of a failed one can be found."""
    return f"org/{org_id}/client/{client_id}/result/{job_id}/{attempt}/{name}"


# ---------------------------------------------------------------- uploads in parts
def part_size(total: int) -> int:
    """At least 16 MB, and larger for files that would need more than 10,000 parts."""
    needed = -(-total // MAX_PARTS)
    return max(16 * MB, -(-needed // MB) * MB)


def start_parts(key: str) -> str:
    return _s3().create_multipart_upload(Bucket=_bucket(), Key=key)["UploadId"]


def sign_part(key: str, storage_id: str, number: int, size: int) -> str:
    """The size is part of the signature, so the link can't be used to store more than was announced."""
    return _s3().generate_presigned_url("upload_part", ExpiresIn=LINK_S * 6, Params={
        "Bucket": _bucket(), "Key": key, "UploadId": storage_id, "PartNumber": number, "ContentLength": size})


def stored_parts(key: str, storage_id: str) -> list[dict]:
    """[{PartNumber, ETag, Size}] of what has arrived."""
    parts = []
    for page in _s3().get_paginator("list_parts").paginate(Bucket=_bucket(), Key=key, UploadId=storage_id):
        parts += page.get("Parts", [])
    return parts


def join_parts(key: str, storage_id: str, parts: list[dict]) -> None:
    _s3().complete_multipart_upload(Bucket=_bucket(), Key=key, UploadId=storage_id, MultipartUpload={
        "Parts": [{"PartNumber": p["PartNumber"], "ETag": p["ETag"]} for p in parts]})


def drop_parts(key: str, storage_id: str) -> None:
    try:
        _s3().abort_multipart_upload(Bucket=_bucket(), Key=key, UploadId=storage_id)
    except ClientError as e:
        if e.response["Error"]["Code"] != "NoSuchUpload":  # already gone is fine
            raise


# ---------------------------------------------------------------- whole files
def size(key: str) -> int | None:
    try:
        return _s3().head_object(Bucket=_bucket(), Key=key)["ContentLength"]
    except ClientError as e:
        if e.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return None
        raise


_covers: dict[tuple, tuple[float, str]] = {}  # what: (when it was signed, the link)


def cover_link(key: str, content_type: str = "image/jpeg") -> str:
    """The link of a picture in a list. The same one for a few minutes: lists are asked for again and again, signing
    takes longer than reading the rows, and the browser only keeps a picture whose address stays."""
    s, now = get_settings(), time.monotonic()
    what = (key, s.storage_bucket, s.storage_endpoint, s.storage_access_key)
    signed, url = _covers.get(what, (0.0, ""))
    if not url or now - signed > LINK_S / 2:
        if len(_covers) >= 20_000:
            _covers.clear()
        url = link(key, content_type)
        _covers[what] = now, url
    return url


def link(key: str, content_type: str, download_as: str | None = None) -> str:
    """Load the row that owns the key through a tenant session first. Anyone who has the link can use it."""
    safe = re.sub(r"[^\w .()-]", "_", download_as or "", flags=re.ASCII)[:100]
    return _s3().generate_presigned_url("get_object", ExpiresIn=LINK_S, Params={
        "Bucket": _bucket(), "Key": key, "ResponseContentType": content_type,
        "ResponseContentDisposition": f'attachment; filename="{safe}"' if download_as else "inline"})


def origin() -> str | None:
    """Where browsers find the files, for the pages' security policy."""
    if not configured():
        return None
    url = urlsplit(link("x", "video/mp4"))
    return f"{url.scheme}://{url.netloc}"


def put(key: str, path: Path, content_type: str) -> None:
    _s3().upload_file(str(path), _bucket(), key, ExtraArgs={"ContentType": content_type})


def put_bytes(key: str, data: bytes, content_type: str) -> None:
    _s3().put_object(Bucket=_bucket(), Key=key, Body=data, ContentType=content_type)


def fetch(key: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _s3().download_file(_bucket(), key, str(path))


def read(key: str, start: int = 0, length: int | None = None) -> bytes:
    """A piece of a file, or all of a small one."""
    span = {"Range": f"bytes={start}-{start + length - 1}"} if length else {}
    return _s3().get_object(Bucket=_bucket(), Key=key, **span)["Body"].read()


def pieces(key: str, size: int = MB) -> Iterator[bytes]:
    yield from _s3().get_object(Bucket=_bucket(), Key=key)["Body"].iter_chunks(size)


def send_part(key: str, storage_id: str, number: int, data: bytes) -> None:
    _s3().upload_part(Bucket=_bucket(), Key=key, UploadId=storage_id, PartNumber=number, Body=data)


def erase_workspace(org_id: uuid.UUID) -> None:
    """Every file, also those that no row knows about."""
    s3, where = _s3(), {"Bucket": _bucket(), "Prefix": f"org/{org_id}/"}
    for page in s3.get_paginator("list_multipart_uploads").paginate(**where):
        for u in page.get("Uploads", []):
            drop_parts(u["Key"], u["UploadId"])
    for page in s3.get_paginator("list_objects_v2").paginate(**where):
        for f in page.get("Contents", []):  # one by one: not every service has the bulk request
            s3.delete_object(Bucket=where["Bucket"], Key=f["Key"])


def delete(key: str) -> None:
    _s3().delete_object(Bucket=_bucket(), Key=key)


def prepare_bucket() -> None:
    """Lets ClipForge's own pages upload, and has storage itself throw away uploads that nobody finished."""
    s3, origin = _s3(), get_settings().public_url.rstrip("/")
    s3.put_bucket_cors(Bucket=_bucket(), CORSConfiguration={"CORSRules": [
        {"AllowedOrigins": [origin], "AllowedMethods": ["GET", "PUT"], "AllowedHeaders": ["*"], "MaxAgeSeconds": 3600}]})
    s3.put_bucket_lifecycle_configuration(Bucket=_bucket(), LifecycleConfiguration={"Rules": [
        {"ID": "unfinished-uploads", "Status": "Enabled", "Filter": {"Prefix": ""},
         "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 8}}]})


def _main() -> None:
    probe = f"check/{uuid.uuid4()}"
    _s3().put_object(Bucket=_bucket(), Key=probe, Body=b"ok")
    assert size(probe) == 2
    delete(probe)
    print("Reading and writing works.")
    try:
        prepare_bucket()
        print("Upload rules are set.")
    except ClientError as e:
        print(f"The key may not change bucket settings ({e.response['Error']['Code']}). Set CORS for {get_settings().public_url}"
              " (GET, PUT) and 'abort incomplete multipart uploads after 8 days' in the provider's console.")


if __name__ == "__main__":
    _main()
