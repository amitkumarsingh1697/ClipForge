from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class WrittenText(HasId, TenantOwned, Base):
    """Something to publish elsewhere that was made from a clip, or ideas for the clip itself."""
    __tablename__ = "texts"
    __table_args__ = (
        UniqueConstraint("org_id", "id"),
        CheckConstraint("kind IN ('linkedin', 'x', 'newsletter', 'blog_outline', 'quote_card', 'ideas')"),
        CheckConstraint("status IN ('writing', 'ready', 'failed')"),
        CheckConstraint("(approved_by IS NULL) = (approved_at IS NULL)"),
        ForeignKeyConstraint(["org_id", "client_id", "clip_id"], ["clips.org_id", "clips.client_id", "clips.id"],
                             ondelete="CASCADE"),
        Index("texts_org_id_clip_id_created_at_idx", "org_id", "clip_id", "created_at"))

    client_id: Mapped[uuid.UUID]
    clip_id: Mapped[uuid.UUID]
    kind: Mapped[str]
    status: Mapped[str]
    by_ai: Mapped[bool]  # the AI has to write it. False: it is written, and at most its picture is made
    title: Mapped[str] = mapped_column(server_default=text("''"))  # on a quote card: who said it
    body: Mapped[str] = mapped_column(server_default=text("''"))
    data: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    picture_key: Mapped[str | None]
    error: Mapped[str | None]
    version: Mapped[int] = mapped_column(server_default=text("1"))
    approved_by: Mapped[str | None]
    approved_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()
    updated_at: Mapped[datetime] = now_column()
