from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, Numeric, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Plan(Base):
    """What a workspace may use. Rows, not code, so limits can change without a release. The app can only read them."""
    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    limits: Mapped[dict]  # see LIMITS in service.py. A missing or null limit means "no limit"
    active: Mapped[bool] = mapped_column(server_default=true())


class Usage(HasId, TenantOwned, Base):
    """A ledger: the app can add rows, never change them. The same key twice counts once."""
    __tablename__ = "usage_records"
    __table_args__ = (UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "idempotency_key"),
                      CheckConstraint("metric IN ('processing_seconds', 'render_seconds')"),
                      ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
                      Index("usage_records_metric_idx", "org_id", "metric", "occurred_at"))

    client_id: Mapped[uuid.UUID | None]  # no foreign key: the count outlives a deleted client
    metric: Mapped[str]
    quantity: Mapped[float] = mapped_column(Numeric(14, 3, asdecimal=False))
    idempotency_key: Mapped[str]
    occurred_at: Mapped[datetime] = now_column()
