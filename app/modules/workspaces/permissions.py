"""What a role can allow, and the eight roles every workspace starts with (docs/MULTI_TENANCY_DESIGN.md, section 2)."""
from __future__ import annotations

from dataclasses import dataclass

OWNER = "owner"

_owner = {"billing.manage", "org.delete"}
_admin = {"org.manage", "members.manage", "clients.create", "audit.view"}
_account = {"clients.manage", "accounts.connect", "reports.send"}
_content = {"brands.manage", "campaigns.manage", "posts.schedule", "posts.publish"}
_make = {"sources.create", "clips.edit", "clips.render"}
_see = {"analytics.view", "reports.view"}

# Only client-side roles may hold this: agency staff can't decide for the client.
CLIENT_ONLY = frozenset({"review.client"})
EXTERNAL_ALLOWED = CLIENT_ONLY | _see
PERMISSIONS = frozenset(_owner | _admin | _account | _content | _make | _see | {"review.internal"} | CLIENT_ONLY)


@dataclass(frozen=True)
class SystemRole:
    name: str
    permissions: frozenset[str]
    all_clients: bool = False
    is_external: bool = False


_content_manager = _content | _make | _see | {"review.internal"}
_account_manager = _content_manager | _account

SYSTEM_ROLES = {
    OWNER: SystemRole("Owner", frozenset(_owner | _admin | _account_manager), all_clients=True),
    "admin": SystemRole("Admin", frozenset(_admin | _account_manager), all_clients=True),
    "account_manager": SystemRole("Account manager", frozenset(_account_manager)),
    "content_manager": SystemRole("Content manager", frozenset(_content_manager)),
    "editor": SystemRole("Editor", frozenset(_make)),
    "reviewer": SystemRole("Reviewer", frozenset({"review.internal"} | _see)),
    "client_approver": SystemRole("Client approver", frozenset(CLIENT_ONLY | _see), is_external=True),
    "viewer": SystemRole("Viewer", frozenset(_see), is_external=True),
}
