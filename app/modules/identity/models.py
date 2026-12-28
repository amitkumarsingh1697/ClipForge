from __future__ import annotations

from datetime import datetime

from sqlalchemy import false
from sqlalchemy.dialects.postgresql import BYTEA, CITEXT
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
    created_at: Mapped[datetime] = now_column()
    updated_at: Mapped[datetime] = now_column()
