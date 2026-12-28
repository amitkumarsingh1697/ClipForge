"""Keep secrets out of log files.

httpx logs every request URL at INFO, and Telegram puts the bot token in the
URL (https://api.telegram.org/bot<TOKEN>/sendMessage), so data/serve.log would
contain the token. Request logs are turned down, and anything that still looks
like a bot token or a token in a URL is masked, in messages and in tracebacks.

LOG_FORMAT=json writes one JSON object per line, for servers that collect logs.
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
from datetime import UTC, datetime

request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)

_PATTERNS = [
    (re.compile(r"(api\.telegram\.org/(?:file/)?bot)[0-9]+:[A-Za-z0-9_-]+"), r"\1***"),
    (re.compile(r"\b[0-9]{6,12}:[A-Za-z0-9_-]{30,}\b"), "***bot-token***"),
    (re.compile(r"((?:access_token|client_secret|refresh_token|token|key)=)[^&\s\"']+", re.I), r"\1***"),
    (re.compile(r"([?&]code=)[^&\s\"']+"), r"\1***"),  # the sign-in code Google sends to the callback
]


def redact(text: str) -> str:
    for pat, rep in _PATTERNS:
        text = pat.sub(rep, text)
    return text


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):  # keep their number and types: uvicorn's access log unpacks them
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        try:
            msg = record.getMessage()
        except Exception:
            return True
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, ()
        return True


def quiet_http_logs() -> None:
    for name in ("httpx", "httpcore", "urllib3", "googleapiclient.discovery"):
        logging.getLogger(name).setLevel(logging.WARNING)
    f = RedactFilter()
    access = logging.getLogger("uvicorn.access")  # has its own handler, so the root filter never sees it
    if not any(isinstance(x, RedactFilter) for x in access.filters):
        access.addFilter(f)
    root = logging.getLogger()
    for h in root.handlers:
        if not any(isinstance(x, RedactFilter) for x in h.filters):
            h.addFilter(f)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
               "level": record.levelname, "logger": record.name, "message": redact(record.getMessage())}
        if rid := request_id.get():
            out["request_id"] = rid
        for key in ("job_id", "error_ref"):
            if value := getattr(record, key, None):
                out[key] = value
        if record.exc_info:
            out["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(out, ensure_ascii=False, default=str)


def setup_logging(fmt: str = "text") -> None:
    """Configure the root logger once per process (a second call changes nothing)."""
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    if fmt == "json":  # uvicorn brings its own text handlers
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            lg = logging.getLogger(name)
            lg.handlers.clear()
            lg.propagate = True
    quiet_http_logs()
