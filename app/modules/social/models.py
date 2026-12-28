from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class SocialAccount(HasId, TenantOwned, Base):
    """A channel, page or profile of a client. It stays after disconnecting, because posts refer to it."""
    __tablename__ = "social_accounts"
    __table_args__ = (
        CheckConstraint("platform IN ('youtube', 'instagram', 'facebook', 'tiktok')"),
        CheckConstraint("status IN ('connected', 'needs_reconnect', 'disconnected')"),
        CheckConstraint("status <> 'connected' OR credential_id IS NOT NULL"),
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        UniqueConstraint("org_id", "client_id", "platform", "external_id"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id", "brand_id"], ["brands.org_id", "brands.client_id", "brands.id"],
                             ondelete="SET NULL (brand_id)"),
        ForeignKeyConstraint(["org_id", "credential_id"], ["credentials.org_id", "credentials.id"]),
        Index("social_accounts_once", "org_id", "platform", "external_id", unique=True,
              postgresql_where=text("status <> 'disconnected'")),
        Index("social_accounts_check", "next_check_at", postgresql_where=text("status = 'connected'")))

    client_id: Mapped[uuid.UUID]
    brand_id: Mapped[uuid.UUID | None]
    platform: Mapped[str]
    external_id: Mapped[str]
    display_name: Mapped[str]
    credential_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(server_default=text("'connected'"))
    expires_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
    last_checked_at: Mapped[datetime | None]
    next_check_at: Mapped[datetime] = now_column()
    warned_at: Mapped[datetime | None]
    connected_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    connected_at: Mapped[datetime] = now_column()
    created_at: Mapped[datetime] = now_column()


class SocialConnection(HasId, TenantOwned, Base):
    """Somebody is signing in at a platform right now."""
    __tablename__ = "social_connections"
    __table_args__ = (
        CheckConstraint("provider IN ('google', 'meta', 'tiktok')"), UniqueConstraint("org_id", "id"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "credential_id"], ["credentials.org_id", "credentials.id"],
                             ondelete="SET NULL (credential_id)"),
        Index("social_connections_expires_at_idx", "expires_at"))

    client_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str]
    state_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    verifier: Mapped[str]
    credential_id: Mapped[uuid.UUID | None]
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = now_column()
