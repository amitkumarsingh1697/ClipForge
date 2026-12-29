from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, false, text
from sqlalchemy.dialects.postgresql import BYTEA, CITEXT, INET
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, now_column


class User(HasId, Base):
    """A person. One login can belong to several workspaces, so this table is global."""
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    name: Mapped[str]
    password_hash: Mapped[str | None]
    email_verified_at: Mapped[datetime | None]
    google_sub: Mapped[str | None] = mapped_column(unique=True)
    totp_secret_enc: Mapped[bytes | None] = mapped_column(BYTEA)
    is_platform_admin: Mapped[bool] = mapped_column(server_default=false())
    disabled_at: Mapped[datetime | None]
    trial_used_at: Mapped[datetime | None]
    terms_version: Mapped[str | None]
    terms_accepted_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = now_column()
    updated_at: Mapped[datetime] = now_column()


class UserSession(HasId, Base):
    """One signed-in browser."""
    __tablename__ = "sessions"
    __table_args__ = (Index("sessions_user_id_idx", "user_id", postgresql_where=text("revoked_at IS NULL")),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None]
    created_at: Mapped[datetime] = now_column()
    last_seen_at: Mapped[datetime] = now_column()
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class UserToken(HasId, Base):
    """The secret in an emailed link. Works once."""
    __tablename__ = "user_tokens"
    __table_args__ = (CheckConstraint("purpose IN ('verify_email', 'reset_password')"),
                      Index("user_tokens_user_id_idx", "user_id"))

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    purpose: Mapped[str]
    token_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
