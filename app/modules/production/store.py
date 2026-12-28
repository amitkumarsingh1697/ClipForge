"""The hosted edition's job store: gives the engine the same rows it knows from SQLite, out of PostgreSQL.

A store sees one project's sources and clips, plus the client's other clips where the engine compares titles and hooks.
Nothing of another client ever reaches it, so nothing can be learned or copied from one client to another.
"""
from __future__ import annotations

import math
import uuid
from typing import Any

from sqlalchemy import cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB

from app.core.tenancy import tenant_session
from app.modules.content.models import Clip, SourceVideo

SOURCE_STATUS = {"queued": "pending", "done": "ready", "failed": "failed"}
CLIP_STATUS = {"queued": "queued", "rendering": "rendering", "failed": "failed"}
COLUMNS = {"source": {"source_type": "origin", "source": "origin_name", "title": "title", "error": "error"},
           "clip": {"title": "title", "error": "error", "start_s": "start_s", "end_s": "end_s", "score": "score"}}
FILES = ("raw_path", "output_path")


def _clean(v: Any) -> Any:
    """What JSON in SQLite accepts and PostgreSQL doesn't: NaN, infinity and the zero character."""
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, str):
        return v.replace("\x00", "")
    if isinstance(v, dict):
        return {_clean(str(k)): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


def _id(job_id: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(job_id)
    except (ValueError, TypeError):
        return None


class HostedJobStore:
    def __init__(self, org_id: uuid.UUID, client_id: uuid.UUID, project_id: uuid.UUID,
                 lease: Any = None):
        self.lease = lease  # app.modules.production.jobs.Lease: checked in every transaction that writes
        self.org_id, self.client_id, self.project_id = org_id, client_id, project_id
        self._kinds: dict[uuid.UUID, type] = {}

    def _session(self):
        return tenant_session(self.org_id)

    def _model(self, s, row_id: uuid.UUID) -> type | None:
        if row_id not in self._kinds:
            for model in (Clip, SourceVideo):
                if s.scalar(select(model.id).where(model.id == row_id, model.client_id == self.client_id)):
                    self._kinds[row_id] = model
        return self._kinds.get(row_id)

    @staticmethod
    def _dict(row: Clip | SourceVideo, source: SourceVideo) -> dict[str, Any]:
        clip = row if isinstance(row, Clip) else None
        return {"id": row.id.hex, "parent_id": source.id.hex if clip else None, "kind": "clip" if clip else "source",
                "source_type": source.origin, "source": source.origin_name,
                "raw_path": row.engine_files.get("raw_path"), "output_path": row.engine_files.get("output_path"),
                "start_s": clip.start_s if clip else None, "end_s": clip.end_s if clip else None,
                "score": clip.score if clip else None, "title": row.title, "status": row.engine_status,
                "error": row.error, "meta": row.engine_meta, "created_at": row.created_at.timestamp(),
                "updated_at": row.updated_at.timestamp()}

    def _clips(self, *where, order) -> list[dict[str, Any]]:
        with self._session() as s:
            rows = s.execute(select(Clip, SourceVideo).join(SourceVideo, SourceVideo.id == Clip.source_id)
                             .where(Clip.client_id == self.client_id, *where).order_by(order))
            return [self._dict(c, v) for c, v in rows]

    # ---- reading
    def get(self, job_id: str) -> dict[str, Any] | None:
        row_id = _id(job_id)
        with self._session() as s:
            model = self._model(s, row_id) if row_id else None
            if model is None:
                return None
            row = s.get(model, row_id)
            return self._dict(row, s.get(SourceVideo, row.source_id) if model is Clip else row) if row else None

    def children(self, job_id: str) -> list[dict[str, Any]]:
        row_id = _id(job_id)
        return self._clips(Clip.source_id == row_id, order=Clip.start_s) if row_id else []

    def _sources(self, q) -> list[dict[str, Any]]:
        with self._session() as s:
            return [self._dict(v, v) for v in s.scalars(q.where(SourceVideo.client_id == self.client_id))]

    def list_sources(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._sources(select(SourceVideo).where(SourceVideo.project_id == self.project_id)
                             .order_by(SourceVideo.created_at.desc()).limit(limit))

    def by_status(self, status: str, kind: str = "clip") -> list[dict[str, Any]]:
        if kind == "clip":
            return self._clips(Clip.engine_status == status, order=Clip.updated_at)
        return self._sources(select(SourceVideo).where(SourceVideo.engine_status == status)
                             .order_by(SourceVideo.updated_at))

    # ---- writing
    def _values(self, model: type, fields: dict[str, Any]) -> dict[str, Any]:
        """The engine's field names -> the columns of the table."""
        clip = model is Clip
        columns, out, files = COLUMNS["clip" if clip else "source"], {}, {}
        for k, v in fields.items():
            if k in FILES:
                files[k] = v
            elif k == "meta":
                out["engine_meta"] = model.engine_meta.op("||")(cast(_clean(v), JSONB))
            elif k == "status":
                out["engine_status"] = v
                if clip:
                    out["render_status"] = CLIP_STATUS.get(v, "ready")
                else:
                    out["status"] = SOURCE_STATUS.get(v, "processing")
            elif k in columns:
                out[columns[k]] = _clean(v)
            else:
                raise ValueError(f"unknown field {k!r}")
        if files:
            out["engine_files"] = model.engine_files.op("||")(cast(files, JSONB))
        return out

    def create(self, kind: str, status: str = "queued", **fields: Any) -> str:
        """The engine makes clips. Sources come from people, through app/modules/content."""
        if kind != "clip":
            raise ValueError("the engine can't add source videos in the hosted edition")
        meta = _clean(fields.pop("meta", {}))
        source_id = _id(fields.pop("parent_id"))
        fields.pop("source_type", None)  # the same as the source's
        fields.pop("source", None)
        clip = Clip(id=uuid.uuid4(), client_id=self.client_id, project_id=self.project_id, source_id=source_id,
                    format=meta.get("format") or "vertical", engine_meta=meta, engine_status=status,
                    render_status=CLIP_STATUS.get(status, "ready"),
                    engine_files={k: fields.pop(k) for k in FILES if k in fields})
        for k, v in fields.items():
            setattr(clip, COLUMNS["clip"][k], _clean(v))
        with self._session() as s:
            if self.lease:
                self.lease.check(s)
            s.add(clip)
        self._kinds[clip.id] = Clip
        return clip.id.hex

    def _write(self, job_id: str, fields: dict[str, Any], froms: tuple[str, ...] | None = None) -> bool:
        """One UPDATE, so writers at the same moment can't lose each other's notes or both win a transition."""
        row_id = _id(job_id)
        with self._session() as s:
            model = self._model(s, row_id) if row_id else None
            if model is None:
                return False
            if self.lease:
                self.lease.check(s)
            q = update(model).where(model.id == row_id, model.client_id == self.client_id)
            if froms is not None:
                q = q.where(model.engine_status.in_(froms))
            done = s.execute(q.values(**self._values(model, fields), updated_at=func.clock_timestamp())
                             .execution_options(synchronize_session=False))
            return done.rowcount == 1

    def update(self, job_id: str, **fields: Any) -> None:
        self._write(job_id, fields)

    def transition(self, job_id: str, from_status: str | tuple[str, ...], to_status: str, **fields: Any) -> bool:
        froms = (from_status,) if isinstance(from_status, str) else tuple(from_status)
        return self._write(job_id, {**fields, "status": to_status}, froms)

    def fail(self, job_id: str, error: str) -> None:
        self.update(job_id, status="failed", error=error[-2000:])
