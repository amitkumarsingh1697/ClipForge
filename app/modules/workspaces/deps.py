"""The permission check of every workspace route.

    def list_clients(ctx: Annotated[Context, Depends(require("clients.manage"))]): ...

tests/test_workspaces.py fails when a route under /orgs/{org_id} has no such check.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends

from app.core.context import Context
from app.modules.identity.deps import From, SignedInUser
from app.modules.workspaces import service
from app.modules.workspaces.permissions import PERMISSIONS


def require(*any_of: str) -> Callable[..., Context]:
    """The signed-in member's context, if their role has one of these permissions. With none given, any member."""
    if unknown := set(any_of) - PERMISSIONS:
        raise ValueError(f"unknown permission: {unknown}")

    def check(org_id: uuid.UUID, who: SignedInUser, visitor: From) -> Context:
        ctx = service.enter(org_id, who, visitor)
        if any_of:
            ctx.need(*any_of)
        return ctx
    check.required_permissions = any_of
    return check


Member = Annotated[Context, Depends(require())]
