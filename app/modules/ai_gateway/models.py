from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKeyConstraint, Identity, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, TenantOwned, now_column


class AiRun(TenantOwned, Base):
    """One request to an AI model. A ledger: the app can add rows, never change them. What was asked and answered is not
    kept, because it holds what a client's people said."""
    __tablename__ = "ai_runs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    client_id: Mapped[uuid.UUID | None]  # no foreign keys: the count outlives a deleted client or job
    job_id: Mapped[uuid.UUID | None]
    purpose: Mapped[str]
    prompt_version: Mapped[str]
    provider: Mapped[str]
    model: Mapped[str]
    outcome: Mapped[str]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_micros: Mapped[int | None] = mapped_column(BigInteger)  # millionths of a US dollar; null when not known
    ms: Mapped[int]
    created_at: Mapped[datetime] = now_column()

    __table_args__ = (ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
                      CheckConstraint("outcome IN ('ok', 'invalid_output', 'refused', 'rate_limited', 'timeout', 'error')"),
                      Index("ai_runs_org_id_created_at_idx", "org_id", created_at.desc()))
