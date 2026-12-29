from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Export(HasId, TenantOwned, Base):
    __tablename__ = "workspace_exports"
    __table_args__ = (
        UniqueConstraint("org_id", "id"),
        CheckConstraint("status IN ('waiting', 'running', 'ready', 'failed')"),
        Index("one_export_at_a_time", "org_id", unique=True, postgresql_where=text("status IN ('waiting', 'running')")))

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(server_default=text("'waiting'"))
    files_done: Mapped[int] = mapped_column(server_default=text("0"))
    files_total: Mapped[int | None]
    object_key: Mapped[str | None]
    bytes: Mapped[int | None] = mapped_column(BigInteger)
    tries: Mapped[int] = mapped_column(server_default=text("0"))
    claim: Mapped[uuid.UUID | None]
    next_try_at: Mapped[datetime] = now_column()
    created_at: Mapped[datetime] = now_column()
    expires_at: Mapped[datetime | None]


class KeptInvoice(Base):
    """Of workspaces that are gone. The app has no access to it."""
    __tablename__ = "kept_invoices"
    number: Mapped[str] = mapped_column(primary_key=True)
    workspace: Mapped[uuid.UUID]
    paid_at: Mapped[datetime]
    invoice: Mapped[dict]
    kept_at: Mapped[datetime] = now_column()


class ErasedWorkspace(Base):
    """The app has no access to it."""
    __tablename__ = "erased_workspaces"
    workspace: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    deleted_at: Mapped[datetime]
    erased_at: Mapped[datetime] = now_column()
