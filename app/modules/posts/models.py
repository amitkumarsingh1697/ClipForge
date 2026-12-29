from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Post(HasId, TenantOwned, Base):
    """One clip for one account. It stays after its clip is deleted, because reports need it."""
    __tablename__ = "posts"
    __table_args__ = (
        CheckConstraint("status IN ('scheduled', 'publishing', 'published', 'failed', 'needs_check', 'cancelled')"),
        CheckConstraint("status <> 'published' OR published_at IS NOT NULL"),
        CheckConstraint("clip_id IS NOT NULL OR status IN ('published', 'cancelled')"),
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id", "clip_id"], ["clips.org_id", "clips.client_id", "clips.id"],
                             ondelete="SET NULL (clip_id)"),
        ForeignKeyConstraint(["org_id", "version_id"], ["clip_versions.org_id", "clip_versions.id"],
                             ondelete="SET NULL (version_id)"),
        ForeignKeyConstraint(["org_id", "client_id", "social_account_id"],
                             ["social_accounts.org_id", "social_accounts.client_id", "social_accounts.id"]),
        Index("posts_once", "org_id", "clip_id", "social_account_id", unique=True, postgresql_where=text("status <> 'cancelled'")),
        Index("posts_org_id_publish_at_idx", "org_id", "publish_at"),
        Index("posts_org_id_client_id_published_at_idx", "org_id", "client_id", "published_at"),
        Index("posts_org_id_social_account_id_idx", "org_id", "social_account_id"),
        Index("posts_due", "publish_at", postgresql_where=text("status IN ('scheduled', 'publishing')")))

    client_id: Mapped[uuid.UUID]
    clip_id: Mapped[uuid.UUID | None]
    version_id: Mapped[uuid.UUID | None]
    social_account_id: Mapped[uuid.UUID]
    title: Mapped[str | None]
    options: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    traits: Mapped[dict] = mapped_column(server_default=text("'{}'"))  # what the clip was like when it went out
    publish_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(server_default=text("'scheduled'"))
    progress: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    claim: Mapped[uuid.UUID | None]
    claimed_until: Mapped[datetime | None]
    next_try_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
    external_id: Mapped[str | None]
    permalink: Mapped[str | None]
    visibility: Mapped[str | None]
    published_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()
