from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, TEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Campaign(HasId, TenantOwned, Base):
    """Several projects for one goal of a client, with one brand."""
    __tablename__ = "campaigns"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        CheckConstraint("status IN ('draft', 'active', 'paused', 'completed', 'archived')"),
        CheckConstraint("ends_on >= starts_on"), CheckConstraint("(budget_minor IS NULL) = (currency IS NULL)"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id", "brand_id"], ["brands.org_id", "brands.client_id", "brands.id"],
                             deferrable=True, initially="DEFERRED"),
        ForeignKeyConstraint(["org_id", "owner_membership_id"], ["memberships.org_id", "memberships.id"],
                             ondelete="SET NULL (owner_membership_id)"),
        Index("campaigns_org_id_client_id_status_idx", "org_id", "client_id", "status"))

    client_id: Mapped[uuid.UUID]
    brand_id: Mapped[uuid.UUID]
    name: Mapped[str]
    brief: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    platforms: Mapped[list[str]] = mapped_column(ARRAY(TEXT), server_default=text("'{}'"))
    starts_on: Mapped[date | None]
    ends_on: Mapped[date | None]
    budget_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None]
    pay: Mapped[dict | None]  # what routes.Pay describes. Empty: nobody pays per view
    status: Mapped[str] = mapped_column(server_default=text("'draft'"))
    owner_membership_id: Mapped[uuid.UUID | None]
    version: Mapped[int] = mapped_column(server_default=text("1"))
    created_at: Mapped[datetime] = now_column()
