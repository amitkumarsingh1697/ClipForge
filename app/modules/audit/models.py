from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, ForeignKeyConstraint, Identity, Index, text
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, TenantOwned, now_column


class AuditEvent(TenantOwned, Base):
    """Append-only: the runtime role has no UPDATE or DELETE on this table. Never put secrets in `detail`."""
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    client_id: Mapped[uuid.UUID | None]
    actor_user: Mapped[uuid.UUID | None]
    actor_label: Mapped[str]
    action: Mapped[str]
    subject_type: Mapped[str]
    subject_id: Mapped[str]
    detail: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    ip: Mapped[str | None] = mapped_column(INET)
    request_id: Mapped[str | None]
    occurred_at: Mapped[datetime] = now_column()

    __table_args__ = (ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
                      Index("audit_events_org_id_occurred_at_idx", "org_id", occurred_at.desc()))
