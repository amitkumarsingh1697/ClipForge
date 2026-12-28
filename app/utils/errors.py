"""Turn exceptions into something safe to show: a stable code, a plain message, and a reference.

The person sees the message and the reference. The traceback, file paths and raw program output go only to the log,
under the same reference.
"""
from __future__ import annotations

import logging
import re
import subprocess
import traceback
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.utils.logs import redact

log = logging.getLogger(__name__)
APP_DIR = Path(__file__).resolve().parents[1]

# HTTP status -> code used in API answers
HTTP_CODES = {400: "bad_request", 401: "not_signed_in", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
              409: "wrong_state", 413: "too_large", 415: "unsupported_type", 422: "invalid", 429: "rate_limited",
              500: "internal_error", 502: "upstream_failed", 503: "not_configured"}


@dataclass(frozen=True)
class PublicError:
    code: str
    message: str
    ref: str = ""


def _clean(text: str, limit: int = 300) -> str:
    text = re.sub(r"\x1b\[[0-9;]*m", "", text).strip()
    return redact(text.removeprefix("ERROR: ").split("\n")[0])[:limit]


def _raised_by_app(e: BaseException) -> bool:
    """True when our own code raised it, so its message was written for the person reading it."""
    frames = traceback.extract_tb(e.__traceback__)
    return bool(frames) and Path(frames[-1].filename).resolve().is_relative_to(APP_DIR)


def public_error(e: BaseException) -> PublicError:
    from app.services.llm import LLMError
    from app.services.social_publisher import PublishError
    from app.utils.media import MediaError

    text = str(e)
    if isinstance(e, PublishError):
        return PublicError("publish_failed", _clean(text))
    if isinstance(e, LLMError):
        return PublicError("ai_unavailable", _clean(text))
    if isinstance(e, (MediaError, subprocess.SubprocessError)):
        if "no video stream" in text:
            return PublicError("no_video", "This file has no video in it.")
        if "timed out" in text:
            return PublicError("media_timeout", "Processing the video took too long and was stopped.")
        return PublicError("media_failed", "The video could not be processed. The file may be damaged or unsupported.")
    if type(e).__module__.startswith("yt_dlp"):
        return PublicError("source_unavailable", _clean(text))
    if type(e).__module__.startswith("googleapiclient"):
        return PublicError("upstream_failed", _clean(f"YouTube answered: {getattr(e, 'reason', '') or 'error'}"))
    if type(e).__module__.startswith("google.auth"):
        return PublicError("reconnect", "YouTube sign-in has expired or was revoked. Connect YouTube again.")
    if isinstance(e, httpx.HTTPError):
        return PublicError("upstream_failed", "The other service could not be reached. Check the internet connection.")
    if isinstance(e, FileNotFoundError):
        return PublicError("file_missing", "A video file this needs is missing. Add the video again.")
    if isinstance(e, (ValueError, RuntimeError, ConnectionError)) and _raised_by_app(e):
        return PublicError("source_unavailable" if isinstance(e, ConnectionError) else "failed", _clean(text))
    return PublicError("internal_error", "Something went wrong inside ClipForge.")


def report(e: BaseException, doing: str, **context: str) -> PublicError:
    """Log the exception in full and return what may be shown."""
    err = public_error(e)
    ref = uuid.uuid4().hex[:8]
    message = f"{err.message} (reference {ref})" if err.code == "internal_error" else err.message
    log.error("%s failed: %s [%s]", doing, err.code, ref, exc_info=e, extra={"error_ref": ref, **context})
    return PublicError(err.code, message, ref)


def stored_error(text: str | None) -> str | None:
    """Errors saved by older versions end with a traceback: keep only the part above it."""
    return _clean(text.split("\nTraceback (most recent call last)")[0]) if text else text
