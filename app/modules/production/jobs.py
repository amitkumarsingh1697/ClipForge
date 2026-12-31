"""The job queue, in PostgreSQL.

A worker takes a job for a minute at a time and keeps extending that. If it dies, the lease runs out and another worker
starts the job again. Every attempt has its own token, and everything an attempt writes checks that token first, so a
worker that was only slow or cut off can't write next to its replacement.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core import storage
from app.core.context import Context
from app.core.errors import ApiError
from app.core.running import switched_on
from app.core.tenancy import TenantSession, claim_from, tenant_session, workspaces_from
from app.modules.audit.service import record
from app.modules.billing import service as billing
from app.modules.clients import service as clients
from app.modules.content.models import Clip, ContentProject, SourceVideo
from app.modules.notifications import service as notifications
from app.modules.production.models import Job, UnusedFile
from app.modules.texts.models import WrittenText

log = logging.getLogger(__name__)
LEASE_S = 60
STOPPED = "Processing stopped several times without finishing. The file may be too large or damaged."


class LeaseLost(RuntimeError):
    """This attempt is no longer the current one. Stop, and write nothing."""


@dataclass(frozen=True)
class Lease:
    org_id: uuid.UUID
    job_id: uuid.UUID
    token: uuid.UUID

    def _where(self):
        return Job.id == self.job_id, Job.lease_token == self.token, Job.status == "running"

    def check(self, s: TenantSession) -> None:
        """In the transaction that writes: holds the job still until it ends."""
        if s.scalar(select(Job.id).where(*self._where()).with_for_update(read=True)) is None:
            raise LeaseLost(str(self.job_id))

    def take(self, s: TenantSession) -> Job:
        job = s.scalar(select(Job).where(*self._where()).with_for_update())
        if job is None:
            raise LeaseLost(str(self.job_id))
        return job


# ---------------------------------------------------------------- queueing
def enqueue(s: TenantSession, kind: str, client_id: uuid.UUID, subject_id: uuid.UUID, key: str | None = None) -> None:
    """In the same transaction as the subject. The same key twice is one job."""
    s.execute(insert(Job).values(org_id=s.org_id, client_id=client_id, kind=kind, subject_id=subject_id,
                                 idempotency_key=key or f"{kind}:{subject_id}")
              .on_conflict_do_nothing(index_elements=[Job.org_id, Job.idempotency_key]))


def forget(s: TenantSession, subject_ids: list[uuid.UUID]) -> None:
    """Before the subjects are deleted. Refuses while a worker is busy with one of them."""
    found = list(s.scalars(select(Job).where(Job.subject_id.in_(subject_ids)).with_for_update()))
    if any(j.status == "running" for j in found):
        raise ApiError(409, "wrong_state", "This is being processed right now. Stop the job first, or wait for it.")
    for job in found:
        s.delete(job)


def unfinished(s: TenantSession, *subjects) -> bool:
    """Is a job for one of these ids, or selects of ids, still to be done?"""
    return s.scalar(select(exists().where(Job.org_id == s.org_id, Job.status.in_(("queued", "running")),
                                          or_(*(Job.subject_id.in_([x] if isinstance(x, uuid.UUID) else x)
                                                for x in subjects)))))


def latest(s: TenantSession, subject_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Job]:
    """The newest job of each of these."""
    q = (select(Job).where(Job.subject_id.in_(list(subject_ids))).distinct(Job.subject_id)
         .order_by(Job.subject_id, Job.created_at.desc()))
    return {j.subject_id: j for j in s.scalars(q)}


def days_ago(days: int):
    return func.now() - timedelta(days=days)


def remove_unused_files() -> int:
    """Delete stored files whose rows are gone, in every workspace."""
    n = 0
    for org_id in workspaces_from("system_orgs_with_unused_files"):
        with tenant_session(org_id) as s:
            for f in s.scalars(select(UnusedFile).limit(500).with_for_update(skip_locked=True)):
                storage.delete(f.object_key)  # deleting one that is already gone is fine
                s.delete(f)
                n += 1
    return n


def _mark_subject(s: TenantSession, job: Job, status: str, error: str | None) -> None:
    if job.kind == "preview":  # a brand has no status: the job itself says how it went
        return
    if job.kind == "write":
        s.execute(update(WrittenText).where(WrittenText.id == job.subject_id).values(
            status="failed" if status == "failed" else "writing", error=error))
        return
    values = {"engine_status": status, "error": error, "updated_at": func.clock_timestamp()}
    if job.kind in ("ingest", "live"):
        model, values["status"] = SourceVideo, {"queued": "pending"}.get(status, status)
    else:
        model, values["render_status"] = Clip, status
    s.execute(update(model).where(model.id == job.subject_id).values(**values))


# ---------------------------------------------------------------- for workers
def claim(worker: str, live: bool = False) -> Lease | None:
    if not switched_on("processing"):
        return None
    row = claim_from("system_claim_live_job" if live else "system_claim_job", worker, LEASE_S)
    return Lease(*row) if row else None


def heartbeat(lease: Lease) -> str:
    """'ok', 'cancel' when somebody asked for that, or 'lost' when the job is not ours any more."""
    with tenant_session(lease.org_id) as s:
        cancel = s.scalar(update(Job).where(*lease._where())
                          .values(lease_until=func.now() + timedelta(seconds=LEASE_S)).returning(Job.cancel_requested))
    return "lost" if cancel is None else "cancel" if cancel else "ok"


def succeed(s: TenantSession, lease: Lease, tell: bool = True) -> Job:
    """In the transaction that saves the result: either both are saved or neither."""
    job = lease.take(s)
    job.status, job.finished_at, job.lease_until = "succeeded", datetime.now(UTC), None
    if job.kind == "ingest":
        _tell(s, job, "video_ready", "The best moments of {video} were found", None)
    elif job.kind == "live" and tell:
        _tell(s, job, "video_ready", "Watching {video} has ended", None)
    return job


def fail(lease: Lease, code: str, message: str) -> None:
    """For problems that trying again would not solve. People can still press Retry."""
    with tenant_session(lease.org_id) as s:
        _end(s, lease.take(s), "failed", code, message)


FAILED = {"ingest": "{video} could not be processed", "live": "{video} is not watched any more"}


def _end(s: TenantSession, job: Job, status: str, code: str, message: str) -> None:
    job.status, job.error_code, job.error = status, code, message
    job.finished_at, job.lease_until = datetime.now(UTC), None
    _mark_subject(s, job, "failed", message)
    if status == "failed":
        _tell(s, job, "failed", FAILED.get(job.kind, "{video} could not be made"), message)


def _tell(s: TenantSession, job: Job, kind: str, words: str, excerpt: str | None) -> None:
    """Whoever added the video, who edits the clip, and who leads the project."""
    if job.kind not in ("ingest", "render", "live"):
        return
    clip_job = job.kind == "render"
    row = s.get(Clip if clip_job else SourceVideo, job.subject_id)
    if row is None:
        return
    source = s.get(SourceVideo, row.source_id) if clip_job else row
    owner = s.scalar(select(ContentProject.owner_membership_id).where(ContentProject.id == row.project_id))
    editor, clip = (row.editor_membership_id, row.id) if clip_job else (None, None)
    words = words.replace("{video}", f"“{row.title}”" if row.title else "A clip" if clip_job else "A video")
    notifications.tell(s, None, f"{kind}:{job.id}:{job.lease_token}", job.client_id, words,
                       f"projects/{row.project_id}" + (f"?clip={clip}" if clip else ""),
                       (kind, {owner, editor, source.created_by}), clip_id=clip, excerpt=excerpt)


def cancelled(lease: Lease) -> None:
    with tenant_session(lease.org_id) as s:
        _end(s, lease.take(s), "cancelled", "cancelled", "Cancelled.")


def give_back(lease: Lease, counts: bool = True) -> None:
    """The attempt did not finish. Queue it again, or give up after the last attempt."""
    with tenant_session(lease.org_id) as s:
        _again(s, lease.take(s), counts)


def _again(s: TenantSession, job: Job, counts: bool) -> None:
    if job.cancel_requested:
        _end(s, job, "cancelled", "cancelled", "Cancelled.")
    elif counts and job.attempt >= job.max_attempts:
        log.error("job %s gave up after %d attempts", job.id, job.attempt)
        _end(s, job, "failed", "stopped", STOPPED)
    else:
        if not counts:  # the server was restarted: not the job's fault
            job.attempt -= 1
        wait = 10 * 4 ** (job.attempt - 1) if counts else 0  # 10 s, 40 s
        job.status, job.lease_token, job.lease_until = "queued", None, None
        job.run_after = datetime.now(UTC) + timedelta(seconds=wait)
        _mark_subject(s, job, "queued", None)


def recover() -> int:
    """Queue the jobs of workers that disappeared. Any worker may run this at any time."""
    n = 0
    for org_id in workspaces_from("system_orgs_with_lost_jobs"):
        with tenant_session(org_id) as s:
            for job in s.scalars(select(Job).where(Job.status == "running", Job.lease_until < func.now())
                                 .with_for_update(skip_locked=True)):
                log.warning("job %s: worker %s disappeared (attempt %d)", job.id, job.worker, job.attempt)
                _again(s, job, counts=True)
                n += 1
    return n


# ---------------------------------------------------------------- for people
def _load(s: TenantSession, ctx: Context, job_id: uuid.UUID) -> Job:
    job = s.scalar(select(Job).where(Job.id == job_id, Job.client_id.in_(clients.visible_ids(ctx))).with_for_update())
    if job is None:
        raise ApiError(404, "not_found", "This job was not found.")
    return job


def listing(ctx: Context, limit: int, client_id: uuid.UUID | None, status: str | None) -> list[Job]:
    q = select(Job).where(Job.kind.in_(("ingest", "render", "live")), Job.client_id.in_(clients.visible_ids(ctx))).order_by(Job.created_at.desc(), Job.id)
    if client_id:
        q = q.where(Job.client_id == client_id)
    if status:
        q = q.where(Job.status == status)
    with ctx.session() as s:
        return list(s.scalars(q.limit(limit)))


def subjects(ctx: Context, found: list[Job]) -> dict[uuid.UUID, SourceVideo | Clip]:
    """The video or clip of each job, for its name, its project and how far it is."""
    ids = [j.subject_id for j in found]
    with ctx.session() as s:
        return {row.id: row for model in (SourceVideo, Clip) for row in s.scalars(select(model).where(model.id.in_(ids)))}


def cancel(ctx: Context, job_id: uuid.UUID) -> Job:
    """A queued job ends at once. A running one is stopped by its worker within seconds."""
    with ctx.session() as s:
        job = _load(s, ctx, job_id)
        if job.status == "queued":
            _end(s, job, "cancelled", "cancelled", "Cancelled.")
        elif job.status == "running" and job.kind == "live":  # saves what it has, and ends by itself
            s.execute(update(SourceVideo).where(SourceVideo.id == job.subject_id).values(
                engine_meta=SourceVideo.engine_meta.op("||")(func.jsonb_build_object("stop_requested", True))))
        elif job.status == "running":
            job.cancel_requested = True
        else:
            raise ApiError(409, "wrong_state", "This job is already finished.")
        record(s, ctx, "job.cancelled", "job", job.id, client_id=job.client_id, kind=job.kind)
        return job


def stop_all(s: TenantSession) -> None:
    """The workspace is deleted."""
    for job in s.scalars(select(Job).where(Job.status.in_(("queued", "running"))).with_for_update()):
        if job.status == "queued":
            _end(s, job, "cancelled", "cancelled", "Cancelled.")
        else:
            job.cancel_requested = True


def retry(ctx: Context, job_id: uuid.UUID) -> Job:
    with ctx.session() as s:
        job = _load(s, ctx, job_id)
        if job.status not in ("failed", "cancelled"):
            raise ApiError(409, "wrong_state", "Only a job that failed or was cancelled can be tried again.")
        billing.need_open(s)
        if job.kind == "live":
            s.execute(update(SourceVideo).where(SourceVideo.id == job.subject_id).values(
                engine_meta=SourceVideo.engine_meta.op("-")("stop_requested")))
        job.status, job.attempt, job.cancel_requested = "queued", 0, False
        job.error = job.error_code = job.finished_at = None
        job.run_after = datetime.now(UTC)
        _mark_subject(s, job, "queued", None)
        record(s, ctx, "job.retried", "job", job.id, client_id=job.client_id, kind=job.kind)
        return job
