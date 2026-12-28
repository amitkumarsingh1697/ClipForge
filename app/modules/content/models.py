from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column

PROJECT_STAGES = ("brief", "intake", "production", "internal_review", "client_review", "scheduled", "published",
                  "archived")


class ContentProject(HasId, TenantOwned, Base):
    """One piece of work for a client. The (org, client, brand) key makes using another client's brand impossible."""
    __tablename__ = "content_projects"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        CheckConstraint(f"stage IN {PROJECT_STAGES}"),
        ForeignKeyConstraint(["org_id", "client_id", "brand_id"], ["brands.org_id", "brands.client_id", "brands.id"]),
        ForeignKeyConstraint(["org_id", "owner_membership_id"], ["memberships.org_id", "memberships.id"],
                             ondelete="SET NULL (owner_membership_id)"),
        Index("content_projects_org_id_client_id_stage_due_at_idx", "org_id", "client_id", "stage", "due_at"))

    client_id: Mapped[uuid.UUID]
    brand_id: Mapped[uuid.UUID]
    name: Mapped[str]
    stage: Mapped[str] = mapped_column(server_default=text("'brief'"))
    owner_membership_id: Mapped[uuid.UUID | None]
    due_at: Mapped[datetime | None]
    options: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    created_at: Mapped[datetime] = now_column()
