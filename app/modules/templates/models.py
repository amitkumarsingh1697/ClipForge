from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKeyConstraint, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Template(HasId, TenantOwned, Base):
    """Choices for making clips, to start a project with. A project copies them, so a later change does not reach it."""
    __tablename__ = "templates"
    __table_args__ = (UniqueConstraint("org_id", "id"),
                      ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
                      UniqueConstraint("org_id", "client_id", "name", postgresql_nulls_not_distinct=True),
                      ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"))

    client_id: Mapped[uuid.UUID | None]  # none: for all clients
    name: Mapped[str]
    about: Mapped[str] = mapped_column(server_default=text("''"))
    options: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    created_at: Mapped[datetime] = now_column()
