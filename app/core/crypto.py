"""Envelope encryption for credentials: AES-256-GCM with a fresh key per secret, itself encrypted with a master key.

`context` says where the secret belongs (workspace, row, provider). It is authenticated, so a row copied to another
workspace does not decrypt. Changing the master key only re-encrypts the small per-secret keys.
"""
from __future__ import annotations

import base64
import binascii
import os
import re
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings
from app.core.errors import ApiError

NONCE = 12


class CannotDecrypt(RuntimeError):
    pass


@dataclass(frozen=True)
class Sealed:
    ciphertext: bytes
    wrapped_key: bytes
    kek_id: str


def master_keys() -> dict[str, bytes]:
    """CREDENTIAL_KEYS=id:base64,older-id:base64. The first one encrypts, all of them decrypt."""
    keys = {}
    for part in filter(None, (p.strip() for p in get_settings().credential_keys.split(","))):
        name, _, value = part.partition(":")
        try:
            key = base64.b64decode(value, validate=True)
        except binascii.Error:
            key = b""
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or len(key) != 32 or name in keys:
            raise RuntimeError("CREDENTIAL_KEYS must be a list of id:key, each key 32 bytes in base64, each id once")
        keys[name] = key
    return keys


def _current() -> tuple[str, bytes]:
    keys = master_keys()
    if not keys:
        raise ApiError(503, "not_configured", "This server can't store keys yet. Please contact its administrator.")
    return next(iter(keys.items()))


def current_key_id() -> str:
    return _current()[0]


def _encrypt(key: bytes, data: bytes, context: str) -> bytes:
    nonce = os.urandom(NONCE)
    return nonce + AESGCM(key).encrypt(nonce, data, context.encode())


def _decrypt(key: bytes, data: bytes, context: str) -> bytes:
    try:
        return AESGCM(key).decrypt(data[:NONCE], data[NONCE:], context.encode())
    except InvalidTag:
        raise CannotDecrypt("this credential does not belong here or was changed") from None


def _unwrap(sealed: Sealed, context: str) -> bytes:
    kek = master_keys().get(sealed.kek_id)
    if kek is None:
        raise CannotDecrypt(f"master key {sealed.kek_id!r} is missing from CREDENTIAL_KEYS")
    return _decrypt(kek, sealed.wrapped_key, context)


def seal(secret: str, context: str) -> Sealed:
    kek_id, kek = _current()
    key = AESGCM.generate_key(256)
    return Sealed(_encrypt(key, secret.encode(), context), _encrypt(kek, key, context), kek_id)


def unseal(sealed: Sealed, context: str) -> str:
    return _decrypt(_unwrap(sealed, context), sealed.ciphertext, context).decode()


def rewrap(sealed: Sealed, context: str) -> Sealed:
    """The same secret under the current master key."""
    kek_id, kek = _current()
    return Sealed(sealed.ciphertext, _encrypt(kek, _unwrap(sealed, context), context), kek_id)
