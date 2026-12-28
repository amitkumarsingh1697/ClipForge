from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import BYTEA
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class DriveLogin(HasId, TenantOwned, Base):
    """The Google Drive of one person in a workspace. Nobody else there can open it."""
    __tablename__ = "drive_logins"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "user_id"),
        CheckConstraint("num_nulls(state_hash, verifier, state_until) IN (0, 3)"),
        ForeignKeyConstraint(["org_id", "user_id"], ["memberships.org_id", "memberships.user_id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "project_id"], ["content_projects.org_id", "content_projects.id"],
                             ondelete="SET NULL (project_id)"),
        ForeignKeyConstraint(["org_id", "credential_id"], ["credentials.org_id", "credentials.id"]))

    user_id: Mapped[uuid.UUID]
    email: Mapped[str | None]
    credential_id: Mapped[uuid.UUID | None]
    state_hash: Mapped[bytes | None] = mapped_column(BYTEA, unique=True)
    verifier: Mapped[str | None]
    project_id: Mapped[uuid.UUID | None]
    state_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = now_column()
