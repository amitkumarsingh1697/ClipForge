"""Page markers for lists that are sorted by one column and the id."""
from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime
from typing import Any

from app.core.errors import ApiError


def marker(value: Any, row_id: uuid.UUID) -> str:
    value = value.isoformat() if isinstance(value, datetime) else value
    return base64.urlsafe_b64encode(json.dumps([value, str(row_id)]).encode()).decode()


def after(cursor: str | None, kind: type = str) -> tuple[Any, uuid.UUID] | None:
    if not cursor:
        return None
    try:
        value, row_id = json.loads(base64.urlsafe_b64decode(cursor))
        return datetime.fromisoformat(value) if kind is datetime else str(value), uuid.UUID(row_id)
    except (ValueError, TypeError, AttributeError):
        raise ApiError(422, "invalid", "This page marker is not valid.", fields={"cursor": "not valid"}) from None
