from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Double, ForeignKey, ForeignKeyConstraint, Index, SmallInteger, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, INET, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column

DECISIONS = "approved", "changes_requested", "rejected"
CLIP = ["org_id", "client_id", "clip_id"], ["clips.org_id", "clips.client_id", "clips.id"]
VERSION = ["org_id", "clip_id", "version_id"], ["clip_versions.org_id", "clip_versions.clip_id", "clip_versions.id"]


class ApprovalRequest(HasId, TenantOwned, Base):
    """One person asks others to look at one version."""
    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), CheckConstraint("stage IN ('internal', 'client')"),
        CheckConstraint("status IN ('pending', 'approved', 'changes_requested', 'rejected', 'superseded', 'cancelled')"),
        ForeignKeyConstraint(*CLIP, ondelete="CASCADE"), ForeignKeyConstraint(*VERSION, ondelete="CASCADE"),
        Index("approval_requests_open", "org_id", "clip_id", "stage", "step", unique=True,
              postgresql_where=text("status = 'pending'")),
        Index("approval_requests_queue", "org_id", "status", "created_at"))

    client_id: Mapped[uuid.UUID]
    clip_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    stage: Mapped[str]
    step: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    status: Mapped[str] = mapped_column(server_default=text("'pending'"))
    note: Mapped[str | None]
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    requested_label: Mapped[str]
    due_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = now_column()


class ApprovalDecision(HasId, TenantOwned, Base):
    """Never changed: the runtime role has no UPDATE and no DELETE on this table."""
    __tablename__ = "approval_decisions"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), CheckConstraint(f"decision IN {DECISIONS}"),
        CheckConstraint("decision = 'approved' OR reason IS NOT NULL"),
        ForeignKeyConstraint(["org_id", "request_id"], ["approval_requests.org_id", "approval_requests.id"],
                             ondelete="CASCADE"),
        Index("approval_decisions_org_id_request_id_idx", "org_id", "request_id"))

    request_id: Mapped[uuid.UUID]
    decision: Mapped[str]
    reason: Mapped[str | None]
    content_hash: Mapped[bytes] = mapped_column(BYTEA)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_label: Mapped[str]
    ip: Mapped[str | None] = mapped_column(INET)
    decided_at: Mapped[datetime] = now_column()


class Comment(HasId, TenantOwned, Base):
    __tablename__ = "comments"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "clip_id", "id"),
        CheckConstraint("visibility IN ('internal', 'client')"), CheckConstraint("at_s >= 0"),
        ForeignKeyConstraint(*CLIP, ondelete="CASCADE"), ForeignKeyConstraint(*VERSION, ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "clip_id", "parent_id"], ["comments.org_id", "comments.clip_id", "comments.id"],
                             ondelete="CASCADE"),
        Index("comments_org_id_clip_id_created_at_idx", "org_id", "clip_id", "created_at"))

    client_id: Mapped[uuid.UUID]
    clip_id: Mapped[uuid.UUID]
    version_id: Mapped[uuid.UUID]
    parent_id: Mapped[uuid.UUID | None]
    visibility: Mapped[str] = mapped_column(server_default=text("'internal'"))
    at_s: Mapped[float | None] = mapped_column(Double)
    body: Mapped[str]
    mentions: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), server_default=text("'{}'"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_label: Mapped[str]
    resolved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = now_column()
