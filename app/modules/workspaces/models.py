from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, false, text
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, TEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Organization(HasId, Base):
    """An agency workspace: the tenant. Its own id plays the part of org_id."""
    __tablename__ = "organizations"
    __table_args__ = (CheckConstraint("retention_days > 0"),)

    name: Mapped[str]
    slug: Mapped[str] = mapped_column(CITEXT, unique=True)
    logo_key: Mapped[str | None]
    brand_colors: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    timezone: Mapped[str] = mapped_column(server_default=text("'Asia/Kolkata'"))
    settings: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    retention_days: Mapped[int] = mapped_column(server_default=text("90"))
    created_at: Mapped[datetime] = now_column()
    deleted_at: Mapped[datetime | None]


class Role(HasId, TenantOwned, Base):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "key"),
                      ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"))

    key: Mapped[str]
    name: Mapped[str]
    permissions: Mapped[list[str]] = mapped_column(ARRAY(TEXT), server_default=text("'{}'"))
    all_clients: Mapped[bool] = mapped_column(server_default=false())
    is_external: Mapped[bool] = mapped_column(server_default=false())
    is_system: Mapped[bool] = mapped_column(server_default=false())


class Membership(HasId, TenantOwned, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "user_id"),
                      CheckConstraint("status IN ('active', 'suspended')"),
                      ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
                      ForeignKeyConstraint(["org_id", "role_id"], ["roles.org_id", "roles.id"]),
                      Index("memberships_user_id_idx", "user_id"))

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(server_default=text("'active'"))
    created_at: Mapped[datetime] = now_column()
