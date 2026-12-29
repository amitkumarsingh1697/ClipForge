"""Videos from Google Drive. Each person signs in with their own Google account and picks files in Google's window; a
worker then copies those files to our storage. ClipForge can open the picked files and nothing else.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePath

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.core import rate_limit
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession, tenant_session
from app.modules.audit.service import record
from app.modules.content import service as content
from app.modules.content.models import ContentProject, SourceVideo
from app.modules.credentials import service as credentials
from app.modules.credentials.models import Credential
from app.modules.drive import google
from app.modules.drive.models import DriveLogin
from app.modules.social.platforms import base
from app.modules.social.platforms import google as sign_in
from app.modules.uploads.service import EXTENSIONS
from app.modules.workspaces.models import Organization

SIGN_IN_FOR = timedelta(minutes=20)
KINDS = {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/x-matroska": ".mkv", "video/webm": ".webm",
         "video/x-m4v": ".m4v"}
CLOSED = "This sign-in is too old, or it was started by someone else. Please start again."
AGAIN = "Sign in to Google Drive again."


@dataclass
class Window:
    """What the page needs to open Google's window."""
    project_id: uuid.UUID
    project: str
    back: str
    email: str
    token: str
    key: str
    app_id: str
    script: str
    kinds: list[str]


@dataclass
class RefusedFile:
    name: str
    why: str


def _hash(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def _redirect() -> str:
    return f"{get_settings().public_url.rstrip('/')}/drive"


def _mine(s: TenantSession, user_id: uuid.UUID, lock: bool = False) -> DriveLogin | None:
    q = select(DriveLogin).where(DriveLogin.user_id == user_id)
    return s.scalar(q.with_for_update() if lock else q)


def status(ctx: Context) -> str | None:
    """The address of the Google account that this person uses here."""
    with ctx.session() as s:
        row = _mine(s, ctx.user_id)
        return row.email if row and row.credential_id else None


# ---------------------------------------------------------------- signing in
def start(ctx: Context, project_id: uuid.UUID, switch: bool) -> str:
    """Where to send the browser: to Google's sign-in, or straight to the page that opens the window."""
    with ctx.session() as s:
        content.takes_videos(s, ctx, project_id)
        if not google.configured():
            raise ApiError(503, "not_configured", "Google Drive is not set up on this server yet.")
        row = _mine(s, ctx.user_id)
        if row and row.credential_id and not switch:
            return f"/drive?org={ctx.org_id}&project={project_id}"
    rate_limit.hit("drive-sign-in", str(ctx.user_id), 60, 3600)
    state, verifier = f"{ctx.org_id.hex}.{secrets.token_urlsafe(32)}", secrets.token_urlsafe(64)
    values = {"state_hash": _hash(state), "verifier": verifier, "project_id": project_id,
              "state_until": datetime.now(UTC) + SIGN_IN_FOR}
    with ctx.session() as s:
        s.execute(insert(DriveLogin).values(org_id=ctx.org_id, user_id=ctx.user_id, **values)
                  .on_conflict_do_update(index_elements=[DriveLogin.org_id, DriveLogin.user_id], set_=values))
    challenge = base64.urlsafe_b64encode(_hash(verifier)).rstrip(b"=").decode()
    return google.sign_in_url(state, challenge, _redirect())


def finish(ctx: Context, state: str, code: str) -> uuid.UUID:
    """The person came back from Google. Works once, and only for who started it. Returns the project."""
    with ctx.session() as s:
        row = s.scalar(select(DriveLogin).where(
            DriveLogin.state_hash == _hash(state), DriveLogin.user_id == ctx.user_id, DriveLogin.project_id.is_not(None),
            DriveLogin.state_until > datetime.now(UTC)).with_for_update())
        if row is None:
            raise ApiError(404, "sign_in_closed", CLOSED)
        verifier, project_id = row.verifier, row.project_id
        row.state_hash = row.verifier = row.state_until = row.project_id = None
    try:
        tokens, email = google.finish(code, verifier, _redirect())
    except base.PlatformError as e:
        raise _refusal(e) from None
    with ctx.session() as s:
        saved = credentials.add(s, "drive", "google", json.dumps(asdict(tokens)))
        row = _mine(s, ctx.user_id, lock=True)
        before, row.credential_id, row.email = row.credential_id, saved.id, email
        s.flush()
        s.execute(delete(Credential).where(Credential.id == before))
        record(s, ctx, "drive.connected", "drive_login", row.id)
    return project_id


def disconnect(ctx: Context) -> None:
    with ctx.session() as s:
        row = _mine(s, ctx.user_id, lock=True)
        if row:
            s.delete(row)  # and with it the secret
            if row.credential_id:
                record(s, ctx, "drive.disconnected", "drive_login", row.id)


def give_back(org_id: uuid.UUID) -> None:
    """The workspace is about to be erased: withdraws everybody's sign-in at Google. Raises base.Unavailable."""
    with tenant_session(org_id) as s:
        rows = [(d.id, json.loads(credentials.reveal(s.get(Credential, d.credential_id))))
                for d in s.scalars(select(DriveLogin).where(DriveLogin.credential_id.is_not(None)))]
    for login_id, saved in rows:
        sign_in.revoke(base.Tokens(**saved))
        with tenant_session(org_id) as s:
            s.execute(delete(DriveLogin).where(DriveLogin.id == login_id))


def _refusal(e: base.PlatformError) -> ApiError:
    if isinstance(e, base.NeedsReconnect):
        return ApiError(409, "drive_sign_in", AGAIN)
    return ApiError(502 if isinstance(e, base.Unavailable) else 422, "platform_refused", str(e))


def _tokens(org_id: uuid.UUID, user_id: uuid.UUID) -> base.Tokens:
    """Tokens that work for some minutes. Raises base.PlatformError."""
    try:
        with tenant_session(org_id) as s:
            row = _mine(s, user_id, lock=True)
            if row is None or row.credential_id is None:
                raise base.NeedsReconnect(AGAIN)
            saved = s.get(Credential, row.credential_id)
            now = base.Tokens(**json.loads(credentials.reveal(saved)))
            if not now.fresh():
                now, _ = sign_in.refresh(now)
                credentials.replace(saved, json.dumps(asdict(now)))
            return now
    except base.NeedsReconnect:
        _lost(org_id, user_id)
        raise


def _lost(org_id: uuid.UUID, user_id: uuid.UUID) -> None:
    with tenant_session(org_id) as s:
        row = _mine(s, user_id, lock=True)
        if row and row.credential_id:
            gone, row.credential_id = row.credential_id, None
            s.flush()
            s.execute(delete(Credential).where(Credential.id == gone))


# ---------------------------------------------------------------- picking
def window(ctx: Context, project_id: uuid.UUID) -> Window:
    """The token in it can open the files this person picked before, and lives for an hour at most."""
    with ctx.session() as s:
        project = content.takes_videos(s, ctx, project_id)
        slug = s.scalar(select(Organization.slug))
    try:
        tokens = _tokens(ctx.org_id, ctx.user_id)
    except base.PlatformError as e:
        raise _refusal(e) from None
    return Window(project.id, project.name, f"/w/{slug}/projects/{project.id}", status(ctx) or "", tokens.access,
                  get_settings().google_picker_key, google.app_id(), base.address(google.PICKER), list(KINDS))


def _problem(d: dict) -> str | None:
    limit = get_settings().hosted_max_upload_gb
    if not _extension(d):
        return f"This is not a video that ClipForge can open. Use one of these: {', '.join(sorted(EXTENSIONS))}"
    if not int(d.get("size") or 0):
        return "This file is empty."
    if int(d["size"]) > limit * 1024 ** 3:
        return f"Files can be up to {limit} GB."
    if not (d.get("capabilities") or {}).get("canDownload"):
        return "Its owner does not allow downloads."
    return None


def _extension(d: dict) -> str | None:
    ext = PurePath(d["name"]).suffix.lower()
    return ext if ext in EXTENSIONS else KINDS.get(d.get("mimeType"))


def add(ctx: Context, project_id: uuid.UUID, file_ids: list[str]) -> tuple[list[SourceVideo], list[RefusedFile]]:
    """The picked files become videos of the project. A worker copies them; this only asks Google what they are."""
    with ctx.session() as s:
        content.takes_videos(s, ctx, project_id)
    rate_limit.hit("uploads", str(ctx.org_id), 1000, 24 * 3600)
    found, refused = [], []
    try:
        tokens = _tokens(ctx.org_id, ctx.user_id)
        for file_id in dict.fromkeys(file_ids):
            try:
                d = google.look(tokens, file_id)
            except base.Refused as e:
                refused.append(RefusedFile("A file", str(e)))
                continue
            if why := _problem(d):
                refused.append(RefusedFile(d["name"], why))
            else:
                found.append(d)
    except base.NeedsReconnect as e:
        _lost(ctx.org_id, ctx.user_id)
        raise _refusal(e) from None
    except base.PlatformError as e:
        raise _refusal(e) from None
    added = []
    with ctx.session() as s:
        # Locked, so that the same files can't be added twice at once
        s.scalar(select(ContentProject.id).where(ContentProject.id == project_id).with_for_update())
        there = set(s.scalars(select(SourceVideo.drive_file_id).where(SourceVideo.project_id == project_id)))
        for d in found:
            if d["id"] in there:
                refused.append(RefusedFile(d["name"], "It is in this project already."))
                continue
            try:
                added.append(content.add_from_drive(s, ctx, project_id, d["id"], d["name"], _extension(d), int(d["size"])))
            except ApiError as e:
                if e.code != "plan_limit":
                    raise
                refused.append(RefusedFile(d["name"], e.message))
    return added, refused


# ---------------------------------------------------------------- for the worker
def copy(org_id: uuid.UUID, user_id: uuid.UUID | None, file_id: str, size: int, path: Path,
         tell: Callable[[int], None]) -> None:
    """Raises base.PlatformError."""
    if user_id is None:
        raise base.NeedsReconnect(AGAIN)
    try:
        google.download(lambda: _tokens(org_id, user_id), file_id, size, path, tell)
    except base.NeedsReconnect:
        _lost(org_id, user_id)
        raise
