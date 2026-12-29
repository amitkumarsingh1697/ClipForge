from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, SmallInteger, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Notification(HasId, TenantOwned, Base):
    """One event, for one person."""
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("email_status IN ('due', 'sending', 'sent', 'skipped', 'failed', 'unknown')"),
        CheckConstraint("email_status IS NULL OR email_after IS NOT NULL"),
        UniqueConstraint("org_id", "membership_id", "event_key"),
        ForeignKeyConstraint(["org_id", "membership_id"], ["memberships.org_id", "memberships.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id", "clip_id"], ["clips.org_id", "clips.client_id", "clips.id"],
                             ondelete="CASCADE"),
        Index("notifications_list", "org_id", "membership_id", text("created_at DESC"), postgresql_where=text("in_app")),
        Index("notifications_event", "org_id", "event_key"), Index("notifications_clip", "org_id", "clip_id"),
        Index("notifications_mail", "email_after", postgresql_where=text("email_status IN ('due', 'sending')")),
        Index("notifications_age", "created_at"))

    client_id: Mapped[uuid.UUID | None]  # none: about the workspace
    clip_id: Mapped[uuid.UUID | None]
    membership_id: Mapped[uuid.UUID]
    event_key: Mapped[str]
    kind: Mapped[str]
    text: Mapped[str]
    excerpt: Mapped[str | None]
    path: Mapped[str]
    in_app: Mapped[bool]
    read_at: Mapped[datetime | None]
    email_status: Mapped[str | None]
    email_after: Mapped[datetime | None]
    email_attempts: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    created_at: Mapped[datetime] = now_column()
