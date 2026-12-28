from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Upload(HasId, TenantOwned, Base):
    __tablename__ = "uploads"
    __table_args__ = (UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
                      CheckConstraint("bytes > 0"), CheckConstraint("part_bytes > 0"),
                      CheckConstraint("status IN ('open', 'complete', 'used')"),
                      ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
                      Index("uploads_unused_idx", "expires_at", postgresql_where=text("status <> 'used'")))

    client_id: Mapped[uuid.UUID]
    name: Mapped[str]
    object_key: Mapped[str] = mapped_column(unique=True)
    storage_id: Mapped[str]
    bytes: Mapped[int] = mapped_column(BigInteger)
    part_bytes: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(server_default=text("'open'"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()
    expires_at: Mapped[datetime]
    completed_at: Mapped[datetime | None]

    def size_of(self, number: int) -> int:
        """Bytes in part `number`, counted from 1. Only the last part is shorter."""
        return min(self.part_bytes, self.bytes - (number - 1) * self.part_bytes)

    @property
    def part_count(self) -> int:
        return -(-self.bytes // self.part_bytes)
