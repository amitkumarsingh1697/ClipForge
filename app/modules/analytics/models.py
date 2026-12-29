from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Double, ForeignKeyConstraint, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, TenantOwned


class PostNumbers(TenantOwned, Base):
    """How a published post is doing, as its platform said last. The history is in `Snapshot`.

    A trigger adds the row when a post is published. When a later question gives nothing, the numbers from before stay,
    with their date, and `missing` says why there are no newer ones."""
    __tablename__ = "post_numbers"
    __table_args__ = (
        ForeignKeyConstraint(["org_id", "client_id", "post_id"], ["posts.org_id", "posts.client_id", "posts.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id", "social_account_id"],
                             ["social_accounts.org_id", "social_accounts.client_id", "social_accounts.id"]),
        Index("post_numbers_next_at_idx", "next_at"), Index("post_numbers_captured_at_idx", "captured_at"),
        Index("post_numbers_org_id_social_account_id_idx", "org_id", "social_account_id"))

    org_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    post_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    client_id: Mapped[uuid.UUID]
    social_account_id: Mapped[uuid.UUID]
    next_at: Mapped[datetime | None] = mapped_column(server_default=text("now()"))
    asked_at: Mapped[datetime | None]
    missing: Mapped[str | None]
    captured_at: Mapped[datetime | None]
    views: Mapped[int | None] = mapped_column(BigInteger)
    likes: Mapped[int | None] = mapped_column(BigInteger)
    comments: Mapped[int | None] = mapped_column(BigInteger)
    shares: Mapped[int | None] = mapped_column(BigInteger)
    saves: Mapped[int | None] = mapped_column(BigInteger)
    avg_watch_s: Mapped[float | None] = mapped_column(Double)
    avg_view_pct: Mapped[float | None] = mapped_column(Double)


class LearnedModel(TenantOwned, Base):
    """What was learned from one client's own posts (learn.py). It is never used for anybody else."""
    __tablename__ = "learned_models"
    __table_args__ = (ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),)

    org_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    client_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    model: Mapped[dict]
    sample_size: Mapped[int]
    trained_at: Mapped[datetime]
