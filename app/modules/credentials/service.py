"""The only code that reads or writes stored secrets. Nothing here returns one to a web page."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import select

from app.core import crypto
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.credentials.models import Credential

log = logging.getLogger(__name__)


def _context(c: Credential) -> str:
    return f"{c.org_id}|{c.id}|{c.purpose}|{c.provider}"


def _sealed(c: Credential) -> crypto.Sealed:
    return crypto.Sealed(c.ciphertext, c.wrapped_key, c.kek_id)


def _store(c: Credential, sealed: crypto.Sealed) -> None:
    c.ciphertext, c.wrapped_key, c.kek_id = sealed.ciphertext, sealed.wrapped_key, sealed.kek_id


def add(s: TenantSession, purpose: str, provider: str, secret: str, hint: str = "") -> Credential:
    c = Credential(id=uuid.uuid4(), org_id=s.org_id, purpose=purpose, provider=provider, hint=hint,
                   created_by=s.user_id)
    _store(c, crypto.seal(secret, _context(c)))
    s.add(c)
    s.flush()
    return c


def replace(c: Credential, secret: str) -> None:
    _store(c, crypto.seal(secret, _context(c)))


def reveal(c: Credential) -> str:
    return crypto.unseal(_sealed(c), _context(c))


def rotate() -> tuple[int, int]:
    """Move every credential to the first key in CREDENTIAL_KEYS. Safe to stop and repeat. Returns (moved, failed)."""
    current, moved, failed = crypto.current_key_id(), 0, 0
    for org_id in workspaces_from("system_orgs_with_old_keys", current):
        with tenant_session(org_id) as s:
            for c in s.scalars(select(Credential).where(Credential.kek_id != current).with_for_update()):
                try:
                    _store(c, crypto.rewrap(_sealed(c), _context(c)))
                    moved += 1
                except crypto.CannotDecrypt as e:
                    failed += 1
                    log.error("credential %s in workspace %s was not moved: %s", c.id, org_id, e)
    return moved, failed
