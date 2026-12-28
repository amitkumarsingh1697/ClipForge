from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Credential(HasId, TenantOwned, Base):
    __tablename__ = "credentials"
    __table_args__ = (UniqueConstraint("org_id", "id"), CheckConstraint("purpose IN ('ai', 'social', 'drive')"),
                      ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
                      Index("credentials_one_ai_key", "org_id", "provider", unique=True,
                            postgresql_where=text("purpose = 'ai'")))

    purpose: Mapped[str]
    provider: Mapped[str]
    hint: Mapped[str] = mapped_column(server_default=text("''"))
    ciphertext: Mapped[bytes] = mapped_column(BYTEA)
    wrapped_key: Mapped[bytes] = mapped_column(BYTEA)
    kek_id: Mapped[str]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()
