from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKeyConstraint, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Brand(HasId, TenantOwned, Base):
    __tablename__ = "brands"
    __table_args__ = (UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
                      UniqueConstraint("org_id", "client_id", "name"),
                      ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"],
                                           ondelete="CASCADE"))

    client_id: Mapped[uuid.UUID]
    name: Mapped[str]
    kit: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    voice: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    kit_version: Mapped[int] = mapped_column(server_default=text("1"))
    logo_key: Mapped[str | None]
    font_key: Mapped[str | None]  # for the captions, under a name of our own (app/core/fonts.py)
    font_name: Mapped[str | None]  # what its maker calls it
    font_scale: Mapped[float | None]
    preview_key: Mapped[str | None]  # a picture of the kit, made by a worker
    preview_version: Mapped[int | None]  # of the kit in that picture
    created_at: Mapped[datetime] = now_column()
    updated_at: Mapped[datetime] = now_column()
