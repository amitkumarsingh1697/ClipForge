"""Who is acting, in which workspace, and what they may do. Every service in app/modules takes one."""
from __future__ import annotations

import uuid
from contextlib import AbstractContextManager
from dataclasses import dataclass

from app.core.errors import ApiError
from app.core.tenancy import TenantSession, tenant_session


@dataclass(frozen=True)
class Context:
    org_id: uuid.UUID
    user_id: uuid.UUID
    user_label: str
    membership_id: uuid.UUID
    role_key: str
    permissions: frozenset[str]
    all_clients: bool  # False: only the clients this member is assigned to
    is_external: bool  # client-side people
    ip: str | None = None

    def session(self) -> AbstractContextManager[TenantSession]:
        """One transaction in this workspace. Commits at the end of the `with` block."""
        return tenant_session(self.org_id, self.user_id)

    def need(self, *any_of: str) -> None:
        if not self.permissions.intersection(any_of):
            raise ApiError(403, "forbidden", "Your role doesn't allow this.")
