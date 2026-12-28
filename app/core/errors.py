from __future__ import annotations


class ApiError(Exception):
    """An answer in the shape of docs/API_DESIGN.md: {error: {code, message, request_id}}."""

    def __init__(self, status: int, code: str, message: str, *, headers: dict[str, str] | None = None,
                 fields: dict[str, str] | None = None):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.headers, self.fields = headers, fields
