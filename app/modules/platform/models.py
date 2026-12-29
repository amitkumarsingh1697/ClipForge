from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Identity, text
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, now_column


class AdminKey(Base):
    """The secret in an administrator's authenticator app. Only scripts/make_admin.py can write one."""
    __tablename__ = "admin_keys"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    ciphertext: Mapped[bytes] = mapped_column(BYTEA)
    wrapped_key: Mapped[bytes] = mapped_column(BYTEA)
    kek_id: Mapped[str]
    last_step: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))


class AdminEvent(Base):
    __tablename__ = "admin_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    admin: Mapped[uuid.UUID | None]
    admin_email: Mapped[str]
    action: Mapped[str]
    subject: Mapped[str] = mapped_column(server_default=text("''"))
    occurred_at: Mapped[datetime] = now_column()
