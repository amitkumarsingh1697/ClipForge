from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, CheckConstraint, Double, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import BYTEA, CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, HasId, TenantOwned, now_column


class Snapshot(TenantOwned, Base):
    """What a platform said about a post at one moment. Empty: it did not say. Zero: it said zero."""
    __tablename__ = "analytics_snapshots"
    __table_args__ = (ForeignKeyConstraint(["org_id", "post_id"], ["posts.org_id", "posts.id"], ondelete="CASCADE"),)

    org_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    post_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    captured_at: Mapped[datetime] = mapped_column(primary_key=True)
    views: Mapped[int | None] = mapped_column(BigInteger)
    likes: Mapped[int | None] = mapped_column(BigInteger)
    comments: Mapped[int | None] = mapped_column(BigInteger)
    shares: Mapped[int | None] = mapped_column(BigInteger)
    saves: Mapped[int | None] = mapped_column(BigInteger)
    avg_watch_s: Mapped[float | None] = mapped_column(Double)
    avg_view_pct: Mapped[float | None] = mapped_column(Double)  # how much of it people see; more than 100 when they see it again


class Report(HasId, TenantOwned, Base):
    """What was posted for a client in some days, and how it did. Its numbers are frozen when it is ready."""
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint("platform IN ('youtube', 'instagram', 'facebook', 'tiktok')"),
        CheckConstraint("status IN ('collecting', 'ready')"), CheckConstraint("last_day >= first_day"),
        CheckConstraint("status <> 'ready' OR captured_at IS NOT NULL"),
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id", "brand_id"], ["brands.org_id", "brands.client_id", "brands.id"],
                             ondelete="SET NULL (brand_id)"),
        ForeignKeyConstraint(["org_id", "client_id", "campaign_id"],
                             ["campaigns.org_id", "campaigns.client_id", "campaigns.id"], ondelete="SET NULL (campaign_id)"),
        Index("reports_org_id_client_id_created_at_idx", "org_id", "client_id", text("created_at DESC")),
        ForeignKeyConstraint(["org_id", "client_id", "schedule_id"],
                             ["report_schedules.org_id", "report_schedules.client_id", "report_schedules.id"],
                             ondelete="SET NULL (schedule_id)"),
        Index("reports_once", "org_id", "schedule_id", "first_day", unique=True),
        Index("reports_collecting", "next_try_at", postgresql_where=text("status = 'collecting'")))

    client_id: Mapped[uuid.UUID]
    brand_id: Mapped[uuid.UUID | None]
    campaign_id: Mapped[uuid.UUID | None]
    platform: Mapped[str | None]
    title: Mapped[str]
    note: Mapped[str | None]
    first_day: Mapped[date]
    last_day: Mapped[date]
    timezone: Mapped[str]
    status: Mapped[str] = mapped_column(server_default=text("'collecting'"))
    data: Mapped[dict] = mapped_column(server_default=text("'{}'"))
    tries: Mapped[int] = mapped_column(server_default=text("0"))
    claim: Mapped[uuid.UUID | None]
    next_try_at: Mapped[datetime] = now_column()
    captured_at: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]
    schedule_id: Mapped[uuid.UUID | None]  # it made itself
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()


class ReportSchedule(HasId, TenantOwned, Base):
    """Makes a report of the last week or month, again and again."""
    __tablename__ = "report_schedules"
    __table_args__ = (
        CheckConstraint("platform IN ('youtube', 'instagram', 'facebook', 'tiktok')"), CheckConstraint("every IN ('week', 'month')"),
        CheckConstraint("NOT send OR jsonb_array_length(recipients) > 0"),
        UniqueConstraint("org_id", "id"), UniqueConstraint("org_id", "client_id", "id"),
        ForeignKeyConstraint(["org_id", "client_id"], ["clients.org_id", "clients.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["org_id", "client_id", "brand_id"], ["brands.org_id", "brands.client_id", "brands.id"],
                             ondelete="SET NULL (brand_id)"),
        ForeignKeyConstraint(["org_id", "client_id", "campaign_id"],
                             ["campaigns.org_id", "campaigns.client_id", "campaigns.id"], ondelete="CASCADE"),
        Index("report_schedules_due", "next_at", postgresql_where=text("active")),
        Index("report_schedules_org_id_client_id_idx", "org_id", "client_id"))

    client_id: Mapped[uuid.UUID]
    brand_id: Mapped[uuid.UUID | None]
    campaign_id: Mapped[uuid.UUID | None]
    platform: Mapped[str | None]
    every: Mapped[str]
    title: Mapped[str]
    note: Mapped[str | None]
    send: Mapped[bool] = mapped_column(server_default=text("false"))
    recipients: Mapped[list[dict]] = mapped_column(JSONB, server_default=text("'[]'"))
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    next_at: Mapped[datetime]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()


class ReportLink(HasId, TenantOwned, Base):
    """For one person of the client, who needs no account. Only the hash of the secret in the link is kept."""
    __tablename__ = "report_links"
    __table_args__ = (
        UniqueConstraint("org_id", "id"),
        ForeignKeyConstraint(["org_id", "client_id", "report_id"], ["reports.org_id", "reports.client_id", "reports.id"],
                             ondelete="CASCADE"),
        CheckConstraint("mail IN ('due', 'sending', 'sent', 'failed', 'unknown')"),
        Index("report_links_mail_due", "mail_at", postgresql_where=text("mail IN ('due', 'sending')")),
        Index("report_links_org_id_report_id_idx", "org_id", "report_id"))

    client_id: Mapped[uuid.UUID]
    report_id: Mapped[uuid.UUID]
    token_hash: Mapped[bytes] = mapped_column(BYTEA, unique=True)
    name: Mapped[str]
    email: Mapped[str] = mapped_column(CITEXT)
    opened_at: Mapped[datetime | None]
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    mail: Mapped[str | None]  # how the courier's email is doing. Empty: a person sent this link
    mail_at: Mapped[datetime | None]
    mail_tries: Mapped[int] = mapped_column(server_default=text("0"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = now_column()
