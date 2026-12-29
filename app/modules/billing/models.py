from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Numeric, UniqueConstraint, false, text, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Plan(Base):
    """What a workspace may use. Rows, not code, so limits can change without a release. The app can only read them."""
    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    limits: Mapped[dict]  # see LIMITS in service.py. A missing or null limit means "no limit"
    active: Mapped[bool] = mapped_column(server_default=true())
    price: Mapped[int | None]  # paise a month, before tax. None: can't be bought
    position: Mapped[int] = mapped_column(server_default=text("0"))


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


class BillingAccount(TenantOwned, Base):
    """The trial and the invoice address of a workspace. The app can't change the first two."""
    __tablename__ = "billing_accounts"
    __table_args__ = (ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),)

    org_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    trial_ends_at: Mapped[datetime | None]
    fixed_plan: Mapped[str | None] = mapped_column(ForeignKey("plans.id"))
    reminded_at: Mapped[datetime | None]
    buyer: Mapped[dict | None]


class Subscription(HasId, TenantOwned, Base):
    """One agreement with the payment provider about one plan. Another plan is always another subscription."""
    __tablename__ = "subscriptions"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("provider", "external_id"),
        CheckConstraint("total > 0"), CheckConstraint("cancel IN ('now', 'end')"),
        CheckConstraint("status IN ('created', 'authenticated', 'active', 'pending', 'halted', 'paused', 'cancelled', "
                        "'completed', 'expired')"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        Index("subscriptions_org_id_created_at_idx", "org_id", "created_at"),
        Index("subscriptions_due", "next_check_at", postgresql_where=text("next_check_at IS NOT NULL")))

    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id"))
    provider: Mapped[str]
    external_id: Mapped[str]
    pay_url: Mapped[str]
    total: Mapped[int]
    tax_percent: Mapped[int] = mapped_column(server_default=text("0"))
    upfront: Mapped[int] = mapped_column(server_default=text("0"))
    status: Mapped[str] = mapped_column(server_default=text("'created'"))
    start_at: Mapped[datetime | None]
    prepaid: Mapped[bool] = mapped_column(server_default=false())
    takes_over_at: Mapped[datetime | None]
    current_end: Mapped[datetime | None]
    past_due_since: Mapped[datetime | None]
    cancel: Mapped[str | None]
    cancelled_at: Mapped[datetime | None]
    keep_until: Mapped[datetime | None]
    entitled_from: Mapped[datetime | None]
    entitled_until: Mapped[datetime | None]
    next_check_at: Mapped[datetime | None] = mapped_column(server_default=text("now()"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()


class Invoice(HasId, TenantOwned, Base):
    """A payment that arrived. Never changed afterwards."""
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "external_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "subscription_id"], ["subscriptions.org_id", "subscriptions.id"], ondelete="CASCADE"),
        Index("invoices_org_id_paid_at_idx", "org_id", "paid_at"))

    subscription_id: Mapped[uuid.UUID]
    external_id: Mapped[str]
    payment_id: Mapped[str | None]
    number: Mapped[str] = mapped_column(unique=True)
    description: Mapped[str]
    net: Mapped[int]
    total: Mapped[int]
    taxes: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'"))
    seller: Mapped[dict]
    buyer: Mapped[dict]
    paid_at: Mapped[datetime]
    created_at: Mapped[datetime] = now_column()


class InvoiceNumber(Base):
    """Only the database function next_invoice_number touches it."""
    __tablename__ = "invoice_numbers"

    series: Mapped[str] = mapped_column(primary_key=True)
    last: Mapped[int]


class ProviderPrice(Base):
    __tablename__ = "provider_prices"

    provider: Mapped[str] = mapped_column(primary_key=True)
    account: Mapped[str] = mapped_column(primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), primary_key=True)
    total: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str]


class PaymentEvent(Base):
    """What the provider told us. The app can add to it only through a database function."""
    __tablename__ = "payment_events"
    __table_args__ = (Index("payment_events_received_at_idx", "received_at"),)

    provider: Mapped[str] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str]
    external_id: Mapped[str | None]
    workspace: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    received_at: Mapped[datetime] = now_column()
