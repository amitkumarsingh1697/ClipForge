from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, Double, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column

PROJECT_STAGES = ("brief", "intake", "production", "internal_review", "client_review", "approved", "scheduled",
                  "published", "archived")


class ContentProject(HasId, TenantOwned, Base):
    """One piece of work for a client. The (org, client, brand) key makes using another client's brand impossible."""
    __tablename__ = "content_projects"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        CheckConstraint(f"stage IN {PROJECT_STAGES}"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id", "brand_id"], ["brands.org_id", "brands.client_id", "brands.id"],
                             deferrable=True, initially="DEFERRED"),
        ForeignKeyConstraint(["org_id", "owner_membership_id"], ["memberships.org_id", "memberships.id"],
                             ondelete="SET NULL (owner_membership_id)"),
        ForeignKeyConstraint(["org_id", "client_id", "campaign_id"],
                             ["campaigns.org_id", "campaigns.client_id", "campaigns.id"],
                             ondelete="SET NULL (campaign_id)"),
        Index("content_projects_org_id_client_id_stage_due_at_idx", "org_id", "client_id", "stage", "due_at"),
        Index("content_projects_org_id_campaign_id_idx", "org_id", "campaign_id"),
        Index("content_projects_org_id_owner_membership_id_due_at_idx", "org_id", "owner_membership_id", "due_at"))

    client_id: Mapped[uuid.UUID]
    brand_id: Mapped[uuid.UUID]
    campaign_id: Mapped[uuid.UUID | None]
    name: Mapped[str]
    stage: Mapped[str] = mapped_column(server_default=text("'brief'"))
    owner_membership_id: Mapped[uuid.UUID | None]
    due_at: Mapped[datetime | None]
    options: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    created_at: Mapped[datetime] = now_column()


class SourceVideo(HasId, TenantOwned, Base):
    __tablename__ = "source_videos"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        UniqueConstraint("org_id", "project_id", "id"),
        CheckConstraint("origin IN ('upload', 'url', 'live', 'drive')"),
        CheckConstraint("origin <> 'drive' OR drive_file_id IS NOT NULL", name="source_videos_drive_check"),
        Index("source_videos_drive_once", "org_id", "project_id", "drive_file_id", unique=True),
        CheckConstraint("status IN ('pending', 'processing', 'ready', 'failed', 'expired')"),
        ForeignKeyConstraint(["org_id", "client_id", "project_id"],
                             ["content_projects.org_id", "content_projects.client_id", "content_projects.id"],
                             ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "project_id", "live_id"],
                             ["source_videos.org_id", "source_videos.project_id", "source_videos.id"],
                             name="source_videos_live_fkey", ondelete="CASCADE"),
        Index("source_videos_live_idx", "org_id", "live_id", postgresql_where=text("live_id IS NOT NULL")),
        Index("source_videos_client_idx", "org_id", "client_id", text("created_at DESC")))

    client_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    origin: Mapped[str]
    origin_name: Mapped[str | None]
    drive_file_id: Mapped[str | None]
    live_id: Mapped[uuid.UUID | None]  # a moment of this stream
    title: Mapped[str | None]
    object_key: Mapped[str | None] = mapped_column(unique=True)
    bytes: Mapped[int | None] = mapped_column(BigInteger)
    duration_s: Mapped[float | None] = mapped_column(Double)
    width: Mapped[int | None]
    height: Mapped[int | None]
    status: Mapped[str] = mapped_column(server_default=text("'pending'"))
    error: Mapped[str | None]
    engine_status: Mapped[str] = mapped_column(server_default=text("'queued'"))
    engine_files: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    engine_meta: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()
    updated_at: Mapped[datetime] = now_column()


class Clip(HasId, TenantOwned, Base):
    __tablename__ = "clips"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        CheckConstraint("format IN ('vertical', 'portrait', 'square', 'landscape')"),
        CheckConstraint("render_status IN ('queued', 'rendering', 'ready', 'failed')"),
        CheckConstraint("review_status IN ('draft', 'internal_review', 'internal_approved', 'client_review', 'changes_requested', "
                        "'approved', 'rejected')"),
        CheckConstraint("num_nulls(work_key, strip_key, work_start_s, work_end_s) IN (0, 4)"),
        CheckConstraint("work_end_s > work_start_s"),
        ForeignKeyConstraint(["org_id", "client_id", "project_id"],
                             ["content_projects.org_id", "content_projects.client_id", "content_projects.id"],
                             ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "project_id", "source_id"],
                             ["source_videos.org_id", "source_videos.project_id", "source_videos.id"],
                             ondelete="CASCADE"),
        Index("clips_client_idx", "org_id", "client_id", "review_status", text("created_at DESC")),
        ForeignKeyConstraint(["org_id", "id", "current_version_id"],
                             ["clip_versions.org_id", "clip_versions.clip_id", "clip_versions.id"],
                             name="clips_current_version_fkey", ondelete="SET NULL (current_version_id)", use_alter=True,
                             deferrable=True, initially="DEFERRED"),
        ForeignKeyConstraint(["org_id", "editor_membership_id"], ["memberships.org_id", "memberships.id"],
                             ondelete="SET NULL (editor_membership_id)"),
        Index("clips_org_id_editor_membership_id_due_at_idx", "org_id", "editor_membership_id", "due_at"),
        Index("clips_source_idx", "org_id", "source_id"), Index("clips_project_idx", "org_id", "project_id"))

    client_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    source_id: Mapped[uuid.UUID]
    title: Mapped[str | None]
    format: Mapped[str]
    start_s: Mapped[float] = mapped_column(Double)
    end_s: Mapped[float] = mapped_column(Double)
    score: Mapped[float | None] = mapped_column(Double)
    render_status: Mapped[str] = mapped_column(server_default=text("'queued'"))
    review_status: Mapped[str] = mapped_column(server_default=text("'draft'"))
    current_version_id: Mapped[uuid.UUID | None]
    editor_membership_id: Mapped[uuid.UUID | None]
    due_at: Mapped[datetime | None]
    work_key: Mapped[str | None]  # the piece of the original that the editor plays, and pictures of it
    strip_key: Mapped[str | None]
    work_start_s: Mapped[float | None] = mapped_column(Double)
    work_end_s: Mapped[float | None] = mapped_column(Double)
    error: Mapped[str | None]
    engine_status: Mapped[str] = mapped_column(server_default=text("'queued'"))
    engine_files: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    engine_meta: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    created_at: Mapped[datetime] = now_column()
    updated_at: Mapped[datetime] = now_column()


class ClipPicture(HasId, TenantOwned, Base):
    """Somebody's own picture for the cover. It stays as long as the clip, because older versions may show it."""
    __tablename__ = "clip_pictures"
    __table_args__ = (ForeignKeyConstraint(["org_id", "clip_id"], ["clips.org_id", "clips.id"], ondelete="CASCADE"),
                      Index("clip_pictures_org_id_clip_id_idx", "org_id", "clip_id"))

    clip_id: Mapped[uuid.UUID]
    object_key: Mapped[str]
    created_at: Mapped[datetime] = now_column()


class ClipVersion(HasId, TenantOwned, Base):
    """A finished render. Never changed: the runtime role has no UPDATE on this table."""
    __tablename__ = "clip_versions"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "clip_id", "id"),
        UniqueConstraint("org_id", "clip_id", "version"),
        ForeignKeyConstraint(["org_id", "clip_id"], ["clips.org_id", "clips.id"], ondelete="CASCADE"))

    clip_id: Mapped[uuid.UUID]
    version: Mapped[int]
    edit_spec: Mapped[dict]
    copy: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    brand_kit_version: Mapped[int | None]
    content_hash: Mapped[bytes] = mapped_column(BYTEA)
    video_key: Mapped[str]
    video_sha256: Mapped[bytes] = mapped_column(BYTEA)
    cover_key: Mapped[str | None]
    bytes: Mapped[int] = mapped_column(BigInteger)
    duration_s: Mapped[float] = mapped_column(Double)
    width: Mapped[int]
    height: Mapped[int]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()
