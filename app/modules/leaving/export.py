"""Everything of a workspace in one ZIP: its data as JSON, its finished clips, its logos and its invoices.

It goes from the storage through this process back into the storage, piece by piece, so it needs neither disk nor much
memory, however large the workspace is.
"""
from __future__ import annotations

import io
import json
import logging
import re
import threading
import uuid
import zipfile
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

from sqlalchemy import LargeBinary, Table, select, update

from app.core import storage
from app.core.models import Base, TenantOwned
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.billing import invoices
from app.modules.billing.models import Invoice
from app.modules.brands.models import Brand
from app.modules.clients.models import Client
from app.modules.content.models import Clip, ClipPicture, ClipVersion
from app.modules.identity import service as identity
from app.modules.leaving.models import Export
from app.modules.notifications import service as notifications
from app.modules.workspaces.models import Membership, Organization
from app.services import subtitles

log = logging.getLogger(__name__)
KEEP, LEASE, TRIES = timedelta(days=7), timedelta(minutes=10), 3

# Tables that hold secrets, or only what ClipForge needs for its own running. Every other table of a workspace is in
LEFT_OUT = {"credentials", "social_connections", "drive_logins", "uploads", "unused_files", "processing_jobs", "notifications", "workspace_exports"}
SECRET = re.compile(r".*_hash(es)?|.*_key|credential_id|verifier|claim|claimed_until|engine_.*|progress|mail|pay_url|storage_id|next_.*_at")

README = """{name}: everything that ClipForge kept, {day}

data/      One file for each kind of thing, in JSON. The ids connect them: a clip's project_id is the id of its project.
clips/     The newest finished version of every clip, with its cover and its captions.
logos/     The logos of the agency and of the brands.
covers/    The pictures that were uploaded for covers.
invoices/  What was paid for ClipForge.

Not in here: your original videos, because you gave them to us and they are deleted after some time, older versions of
clips, and passwords, keys and permissions, because those must not lie around in a file.
"""


class Stopped(Exception):
    pass


class _Upload(io.RawIOBase):
    """A file that is sent to the storage while it is written."""

    def __init__(self, key: str, expected: int):
        self.key, self.size, self.parts = key, storage.part_size(expected), 0
        self.waiting, self.total, self.storage_id = bytearray(), 0, storage.start_parts(key)

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self.waiting += data
        self.total += len(data)
        while len(self.waiting) >= self.size:
            self._send(self.size)
        return len(data)

    def _send(self, n: int) -> None:
        self.parts += 1
        storage.send_part(self.key, self.storage_id, self.parts, bytes(self.waiting[:n]))
        del self.waiting[:n]

    def finish(self) -> None:
        if self.waiting:
            self._send(len(self.waiting))
        storage.join_parts(self.key, self.storage_id, storage.stored_parts(self.key, self.storage_id))


def _columns(t: Table) -> list:
    return [c for c in t.columns if c.name != "org_id" and not SECRET.fullmatch(c.name) and not isinstance(c.type, LargeBinary)]


def tables() -> Iterator[Table]:
    for m in sorted(Base.registry.mappers, key=lambda m: m.local_table.name):
        if issubclass(m.class_, TenantOwned) and m.local_table.name not in LEFT_OUT:
            yield m.local_table


def _name(text: str | None, fallback: str) -> str:
    """Safe on every system, and still readable."""
    return re.sub(r'[\x00-\x1f<>:"/\\|?*]+', " ", text or "").strip(" .")[:80] or fallback


def _json(row) -> bytes:
    return json.dumps(dict(row._mapping), default=str, ensure_ascii=False, indent=1).encode()


def _data(s: TenantSession, z: zipfile.ZipFile) -> None:
    org = s.scalar(select(Organization))
    z.writestr("README.txt", README.format(name=org.name, day=f"{datetime.now(UTC):%Y-%m-%d}"))
    z.writestr("data/workspace.json", json.dumps({"id": str(org.id), "name": org.name, "timezone": org.timezone, "settings": org.settings,
                                                  "created_at": str(org.created_at)}, ensure_ascii=False, indent=1))
    people = identity.people(s.scalars(select(Membership.user_id)))
    z.writestr("data/people.json", json.dumps([{"user_id": str(u.id), "name": u.name, "email": u.email} for u in people.values()],
                                              ensure_ascii=False, indent=1))
    for t in tables():
        with z.open(f"data/{t.name}.json", "w", force_zip64=True) as f:
            f.write(b"[")
            rows = s.execute(select(*_columns(t)).where(t.c.org_id == s.org_id), execution_options={"yield_per": 500})
            for i, row in enumerate(rows):
                f.write(b",\n" * bool(i) + _json(row))
            f.write(b"]\n")


def _files(s: TenantSession) -> list[tuple[str, str | None, bytes | None]]:
    """(name in the ZIP, key in the storage, or what to write instead)"""
    found: list = []
    org = s.scalar(select(Organization))
    if org.logo_key:
        found.append(("logos/agency.png", org.logo_key, None))
    names = {c.id: f"{_name(c.name, 'client')} {str(c.id)[:4]}" for c in s.scalars(select(Client))}
    for b in s.scalars(select(Brand).where(Brand.logo_key.is_not(None))):
        found.append((f"logos/{names[b.client_id]}, {_name(b.name, 'brand')}.png", b.logo_key, None))
    for clip, v in s.execute(select(Clip, ClipVersion).join(ClipVersion, ClipVersion.id == Clip.current_version_id).order_by(Clip.created_at)):
        base = f"clips/{names[clip.client_id]}/{_name(clip.title, 'clip')} {str(clip.id)[:8]}"
        found.append((base + ".mp4", v.video_key, None))
        if v.cover_key:
            found.append((base + ".jpg", v.cover_key, None))
        if cues := v.edit_spec.get("cues"):
            found.append((base + ".srt", None, subtitles.srt(cues).encode()))
    for picture, clip in s.execute(select(ClipPicture, Clip).join(Clip, Clip.id == ClipPicture.clip_id).order_by(ClipPicture.created_at)):
        found.append((f"covers/{names[clip.client_id]}/{_name(clip.title, 'clip')} {str(picture.id)[:8]}.jpg", picture.object_key, None))
    for i in s.scalars(select(Invoice).order_by(Invoice.number)):
        found.append((f"invoices/{i.number.replace('/', '-')}.pdf", None, invoices.draw(i)))
    return found


def make(org_id: uuid.UUID, key: str, step: Callable[[int, int], None]) -> int:
    """Returns the size. `step` hears how many files are done, and can end it with an exception."""
    with tenant_session(org_id) as s:
        files = _files(s)
        expected = sum(s.scalars(select(ClipVersion.bytes).join(Clip, Clip.current_version_id == ClipVersion.id)))
    out = _Upload(key, expected * 11 // 10 + 200 * storage.MB)
    try:
        with zipfile.ZipFile(out, "w") as z:
            step(0, len(files))
            with tenant_session(org_id) as s:
                _data(s, z)
            for n, (name, stored, content) in enumerate(files, 1):
                if stored and storage.size(stored) is None:  # deleted since
                    log.warning("a file of workspace %s is missing", org_id)
                elif stored:
                    with z.open(name, "w", force_zip64=True) as f:
                        for piece in storage.pieces(stored):
                            f.write(piece)
                            step(n - 1, len(files))
                else:
                    z.writestr(name, content)
                step(n, len(files))
        out.finish()
    except BaseException:
        storage.drop_parts(key, out.storage_id)
        raise
    return out.total


# ---------------------------------------------------------------- for the courier
def _claim(org_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID, bool] | None:
    with tenant_session(org_id) as s:
        row = s.scalar(select(Export).where(Export.status.in_(("waiting", "running")), Export.next_try_at <= datetime.now(UTC))
                       .with_for_update(skip_locked=True))
        if row is None:
            return None
        row.status, row.claim, row.tries, row.next_try_at = "running", uuid.uuid4(), row.tries + 1, datetime.now(UTC) + LEASE
        return row.id, row.claim, row.tries >= TRIES


def _one(org_id: uuid.UUID, export_id: uuid.UUID, claim: uuid.UUID, last: bool, stopping: threading.Event) -> None:
    mine = update(Export).where(Export.id == export_id, Export.claim == claim)
    said = [datetime.min.replace(tzinfo=UTC)]

    def step(done: int, total: int) -> None:
        now = datetime.now(UTC)
        if stopping.is_set():
            raise Stopped
        if now - said[0] > timedelta(seconds=2):
            said[0] = now
            with tenant_session(org_id) as s:
                if not s.execute(mine.values(files_done=done, files_total=total, next_try_at=now + LEASE)).rowcount:
                    raise Stopped  # another courier has it

    key = f"org/{org_id}/export/{uuid.uuid4()}.zip"
    try:
        size = make(org_id, key, step)
    except Stopped:
        with tenant_session(org_id) as s:
            s.execute(mine.values(status="waiting", next_try_at=datetime.now(UTC), tries=Export.tries - 1, claim=None))
        return
    except Exception:
        log.exception("the export of workspace %s", org_id)
        with tenant_session(org_id) as s:
            s.execute(mine.values(status="failed" if last else "waiting", next_try_at=datetime.now(UTC) + timedelta(minutes=5), claim=None))
            if last:
                notifications.tell_owners(s, f"export:{export_id}", "The download of everything could not be made. Please try again, or write to us",
                                          "settings/data")
        return
    with tenant_session(org_id) as s:
        kept = s.execute(mine.values(status="ready", object_key=key, bytes=size, files_done=Export.files_total, claim=None,
                                     expires_at=datetime.now(UTC) + KEEP)).rowcount
        if kept:
            notifications.tell_owners(s, f"export:{export_id}", "The download of everything is ready. It can be fetched for 7 days", "settings/data")
    if not kept:
        storage.delete(key)


def make_due(stopping: threading.Event) -> None:
    if not storage.configured():
        return
    for org_id in workspaces_from("system_orgs_with_exports"):
        with tenant_session(org_id) as s:
            for old in s.scalars(select(Export).where(Export.expires_at <= datetime.now(UTC)).with_for_update()):
                s.delete(old)  # the database notes the file for deletion
        if claimed := _claim(org_id):
            _one(org_id, *claimed, stopping)
        if stopping.is_set():
            return
