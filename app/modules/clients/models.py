from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Client(HasId, TenantOwned, Base):
    __tablename__ = "clients"
    __table_args__ = (UniqueConstraint("org_id", "id"),
                      CheckConstraint("status IN ('active', 'paused', 'archived')"),
                      ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
                      Index("clients_org_id_status_name_idx", "org_id", "status", "name"))

    name: Mapped[str]
    company: Mapped[str | None]
    logo_key: Mapped[str | None]
    website: Mapped[str | None]
    timezone: Mapped[str | None]
    preferences: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    approval_policy: Mapped[dict] = mapped_column(server_default=text("""'{"internal": true, "client": true}'"""))
    rights_attested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    rights_attested_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(server_default=text("'active'"))
    created_at: Mapped[datetime] = now_column()
    updated_at: Mapped[datetime] = now_column()


class ClientAssignment(TenantOwned, Base):
    """Which members may see which clients (roles with all_clients see every one)."""
    __tablename__ = "client_assignments"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "membership_id"], ["memberships.org_id", "memberships.id"], ondelete="CASCADE"),
        Index("client_assignments_org_id_membership_id_idx", "org_id", "membership_id"))

    org_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    client_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    membership_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
