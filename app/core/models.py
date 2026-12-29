"""Base classes for the tables of the hosted edition."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import TEXT, DateTime, MetaData, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData()
    type_annotation_map = {datetime: DateTime(timezone=True), dict: JSONB, str: TEXT}


class HasId:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
                                          server_default=text("gen_random_uuid()"))


class TenantOwned:
    """A row that belongs to one workspace. TenantSession filters these and fills in org_id.

    The matching migration must call enable_tenant_rls(table). tests/test_tenancy.py checks that.
    """
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)


class Tenant(HasId):
    """The workspace itself. Its own id plays the part of org_id. People may read the names of all their workspaces, so
    the database alone doesn't narrow this down to one."""


def now_column() -> Mapped[datetime]:
    return mapped_column(server_default=text("now()"))
