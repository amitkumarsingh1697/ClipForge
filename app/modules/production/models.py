from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, UniqueConstraint, false, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Job(HasId, TenantOwned, Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "idempotency_key"),
        CheckConstraint("kind IN ('ingest', 'render', 'preview', 'write', 'live')"),
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        Index("processing_jobs_due", "run_after", postgresql_where=text("status = 'queued'")),
        Index("processing_jobs_running", "org_id", "lease_until", postgresql_where=text("status = 'running'")),
        Index("processing_jobs_subject", "org_id", "subject_id"))

    client_id: Mapped[uuid.UUID]
    kind: Mapped[str]
    subject_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default=text("'queued'"))
    idempotency_key: Mapped[str]
    attempt: Mapped[int] = mapped_column(server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(server_default=text("3"))
    run_after: Mapped[datetime] = now_column()
    lease_token: Mapped[uuid.UUID | None]
    lease_until: Mapped[datetime | None]
    worker: Mapped[str | None]
    cancel_requested: Mapped[bool] = mapped_column(server_default=false())
    error_code: Mapped[str | None]
    error: Mapped[str | None]
    created_at: Mapped[datetime] = now_column()
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class UnusedFile(HasId, TenantOwned, Base):
    """A stored file whose row is gone. Triggers in the database write these, and workers delete the files."""
    __tablename__ = "unused_files"
    __table_args__ = (UniqueConstraint("org_id", "id"),)

    object_key: Mapped[str]
    created_at: Mapped[datetime] = now_column()
