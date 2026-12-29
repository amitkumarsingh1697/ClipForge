"""The seam between the clipping engine and whoever runs it.

The engine (app/pipeline.py, app/services) has five connections to the outside, and each asks here first:

  settings     config.get_settings()     options, and the folder that all of the engine's files are in
  jobs         job_store.get_store()     where sources, clips and progress are recorded
  preferences  runtime_settings.load()   AI provider, watermark, music volume
  dispatch     pipeline._dispatch()      who runs the next step
  ai           llm.chat_json()           the monthly AI budget, and the log of AI runs

The local edition sets nothing, and the engine uses .env, SQLite, settings.json and its own threads as always.
The hosted edition runs each job inside `use(context)`. Campaigns, learned weights and platform tokens are files in the
data folder, and a hosted job gets its own empty folder, so they can't be shared by accident.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from typing import Any, Protocol


class JobStorePort(Protocol):
    """tests/test_engine_contract.py runs the same checks on every implementation."""
    def create(self, kind: str, status: str = "queued", **fields: Any) -> str: ...
    def get(self, job_id: str) -> dict[str, Any] | None: ...
    def children(self, job_id: str) -> list[dict[str, Any]]: ...
    def list_sources(self, limit: int = 50) -> list[dict[str, Any]]: ...
    def by_status(self, status: str, kind: str = "clip") -> list[dict[str, Any]]: ...
    def update(self, job_id: str, **fields: Any) -> None: ...
    def transition(self, job_id: str, from_status: str | tuple[str, ...], to_status: str, **fields: Any) -> bool: ...
    def fail(self, job_id: str, error: str) -> None: ...


class AiPort(Protocol):
    """Asked around every request to an AI model."""
    def refusal(self) -> str | None: ...  # why no model may be asked now, in words for the person, or None
    def record(self, run: Any) -> None: ...  # app.services.llm.Run


@dataclass(frozen=True)
class EngineContext:
    settings: Any  # app.config.Settings, with data_dir pointing at this job's own folder
    jobs: JobStorePort
    preferences: dict[str, Any]
    dispatch: Callable[[str, str], None]  # (task name, job id)
    ai: AiPort | None = None


class NoEngineContext(RuntimeError):
    pass


_context: ContextVar[EngineContext | None] = ContextVar("engine_context", default=None)
_required = False


def current() -> EngineContext | None:
    """None in the local edition."""
    ctx = _context.get()
    if ctx is None and _required:
        raise NoEngineContext("the hosted edition may use the engine only inside a job's context")
    return ctx


def current_settings() -> Any | None:
    """The hosted edition's own code reads settings outside of jobs too, so a missing context is not an error here."""
    ctx = _context.get()
    return ctx.settings if ctx else None


def require_context() -> None:
    """Called once by the hosted edition. From then on nothing can fall back to the local edition's shared files."""
    global _required
    _required = True


@contextmanager
def use(ctx: EngineContext) -> Iterator[None]:
    token = _context.set(ctx)
    try:
        yield
    finally:
        _context.reset(token)


def carry(fn: Callable) -> Callable:
    """For code that starts a thread: threads don't inherit the context by themselves."""
    ctx = copy_context()
    return lambda *a, **k: ctx.copy().run(fn, *a, **k)
