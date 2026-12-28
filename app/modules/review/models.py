from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Double, ForeignKey, ForeignKeyConstraint, Index, SmallInteger, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, CITEXT, INET, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column

DECISIONS = "approved", "changes_requested", "rejected"
CLIP = ["org_id", "client_id", "clip_id"], ["clips.org_id", "clips.client_id", "clips.id"]
VERSION = ["org_id", "clip_id", "version_id"], ["clip_versions.org_id", "clip_versions.clip_id", "clip_versions.id"]


LINK = ["org_id", "link_id"], ["approval_links.org_id", "approval_links.id"]


class ApprovalLink(HasId, TenantOwned, Base):
    """For one person of the client, who needs no account. Only the hash of the secret in the link is kept."""
    __tablename__ = "approval_links"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("token_hash"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        Index("approval_links_org_id_client_id_created_at_idx", "org_id", "client_id", "created_at"),
        Index("approval_links_requests", "request_ids", postgresql_using="gin"))

    client_id: Mapped[uuid.UUID]
    token_hash: Mapped[bytes] = mapped_column(BYTEA)
    reviewer_name: Mapped[str]
    reviewer_email: Mapped[str] = mapped_column(CITEXT)
    request_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    note: Mapped[str | None]
    code_hash: Mapped[bytes | None] = mapped_column(BYTEA)
    code_until: Mapped[datetime | None]
    proof_hashes: Mapped[list[bytes]] = mapped_column(ARRAY(BYTEA), server_default=text("'{}'"))
    opened_at: Mapped[datetime | None]
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_label: Mapped[str]
    created_at: Mapped[datetime] = now_column()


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
        CheckConstraint("on_behalf_of IS NULL OR reason IS NOT NULL", name="approval_decisions_recorded_check"),
        ForeignKeyConstraint(*LINK, ondelete="SET NULL (link_id)"),
        ForeignKeyConstraint(["org_id", "request_id"], ["approval_requests.org_id", "approval_requests.id"],
                             ondelete="CASCADE"),
        Index("approval_decisions_org_id_request_id_idx", "org_id", "request_id"))

    request_id: Mapped[uuid.UUID]
    decision: Mapped[str]
    reason: Mapped[str | None]
    content_hash: Mapped[bytes] = mapped_column(BYTEA)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    link_id: Mapped[uuid.UUID | None]
    on_behalf_of: Mapped[str | None]  # who said it, when a colleague wrote down what they heard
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
        ForeignKeyConstraint(*LINK, ondelete="SET NULL (link_id)"),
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
    link_id: Mapped[uuid.UUID | None]
    actor_label: Mapped[str]
    resolved_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = now_column()
