"""The job store while a live stream is watched, and when someone chooses from its moments.

A moment is a source video of its own (`live_id` is its stream), so that its clips are edited, rendered and kept like all
others. For the engine it is what it is in the original app: a row of the kind "moment" that belongs to the stream.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import aliased

from app.core import storage
from app.core.errors import ApiError
from app.modules.billing import service as billing
from app.modules.content.models import Clip, SourceVideo
from app.modules.production.store import HostedJobStore, _clean, _id
from app.utils.media import probe

FILE = "moment:"  # stands for the file of a moment, which is in the storage
CHOICE = ("start_s", "end_s", "score")


class LiveStore(HostedJobStore):
    @staticmethod
    def _moment(row: SourceVideo) -> dict[str, Any]:
        meta = row.engine_meta
        return {"id": row.id.hex, "parent_id": row.live_id.hex, "kind": "moment", "source_type": "live", "source": row.origin_name,
                "raw_path": f"{FILE}{row.id.hex}", "output_path": None, **{k: meta.get(k) for k in CHOICE},
                "title": row.title, "status": row.engine_status, "error": row.error,
                "meta": {**meta, "stored": row.object_key is not None}, "created_at": row.created_at.timestamp(),
                "updated_at": row.updated_at.timestamp()}

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._session() as s:
            row = s.scalar(select(SourceVideo).where(SourceVideo.id == _id(job_id), SourceVideo.client_id == self.client_id,
                                                     SourceVideo.live_id.is_not(None)))
            if row:
                return self._moment(row)
        job = super().get(job_id)
        if job and job["meta"].get("named") is False:
            job["title"] = None  # it has only a stand-in until the site has told the stream's name
        return job

    def update(self, job_id: str, **fields: Any) -> None:
        if "title" in fields:
            if title := fields.pop("title"):
                fields |= {"title": title[:100], "meta": {**fields.get("meta", {}), "named": True}}
        super().update(job_id, **fields)

    def moments(self, job_id: str | None = None) -> list[dict[str, Any]]:
        if job_id is None:  # the engine tidies up its own disk with this; here the storage has its own rules
            return []
        with self._session() as s:
            rows = s.scalars(select(SourceVideo).where(SourceVideo.live_id == _id(job_id), SourceVideo.client_id == self.client_id)
                             .order_by(SourceVideo.created_at))
            return [self._moment(r) for r in rows]

    def children(self, job_id: str) -> list[dict[str, Any]]:
        moment = aliased(SourceVideo)
        return self._clips(Clip.source_id.in_(select(moment.id).where(moment.live_id == _id(job_id))), order=Clip.created_at)

    def create(self, kind: str, status: str = "queued", **fields: Any) -> str:
        if kind == "clip":
            return super().create(kind, status, **{**fields, "parent_id": fields["raw_path"].removeprefix(FILE)})
        file, stream_id, meta = Path(fields["raw_path"]), _id(fields["parent_id"]), fields["meta"]
        size, picture = file.stat().st_size, probe(file)
        key = storage.new_key(self.org_id, self.client_id, "source", ".mp4")
        storage.put(key, file, "video/mp4")
        try:
            with self._session() as s:
                if self.lease:
                    self.lease.check(s)
                billing.need(s, "storage_gb", size / billing.GB)
                stream = s.get(SourceVideo, stream_id)
                row = SourceVideo(
                    client_id=self.client_id, project_id=self.project_id, live_id=stream_id, origin="live",
                    origin_name=stream.origin_name, title=fields["title"], object_key=key, bytes=size, created_by=stream.created_by,
                    duration_s=picture.duration, width=picture.width, height=picture.height, status="ready", engine_status=status,
                    engine_meta=_clean({"options": stream.engine_meta.get("options") or {}, **meta, **{k: fields[k] for k in CHOICE}}))
                s.add(row)
                s.flush()
                moment_id = row.id.hex
        except ApiError as e:
            storage.delete(key)
            raise RuntimeError(e.message) from None  # the person reads it
        except BaseException:
            storage.delete(key)
            raise
        file.unlink()
        return moment_id

    def transition(self, job_id: str, from_status: str | tuple[str, ...], to_status: str, **fields: Any) -> bool:
        if (self.get(job_id) or {}).get("kind") != "moment":
            return super().transition(job_id, from_status, to_status, **fields)
        froms = (from_status,) if isinstance(from_status, str) else tuple(from_status)
        here = SourceVideo.id == _id(job_id), SourceVideo.client_id == self.client_id, SourceVideo.engine_status.in_(froms)
        with self._session() as s:
            if self.lease:
                self.lease.check(s)
            if to_status == "dropped":  # its file follows within a minute, see unused_files
                row = s.scalar(select(SourceVideo).where(*here).with_for_update())
                if row:
                    s.delete(row)
                return row is not None
            meta = func.jsonb_build_object(*[x for k, v in fields.items() for x in (k, v)])
            done = s.execute(update(SourceVideo).where(*here).values(
                engine_status=to_status, engine_meta=SourceVideo.engine_meta.op("||")(meta), updated_at=func.clock_timestamp())
                .execution_options(synchronize_session=False))
            return done.rowcount == 1


def store_for(row: SourceVideo, org_id: uuid.UUID, lease: Any = None) -> LiveStore:
    return LiveStore(org_id, row.client_id, row.project_id, lease)
