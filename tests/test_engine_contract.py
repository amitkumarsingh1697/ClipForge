"""F-4: the engine works the same on SQLite and on the hosted database, and hosted jobs can't touch each other."""
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import pipeline
from app.config import get_settings
from app.engine import context
from app.utils import progress, runtime_settings
from app.utils.job_store import JobStore, get_store


@pytest.fixture
def hosted_world(request, monkeypatch):
    """Two agencies; the first has two clients. `source(client)` adds an uploaded video, as the API does."""
    pytest.importorskip("pg")
    request.getfixturevalue("db")
    from app.core.db import global_session
    from app.core.tenancy import tenant_session
    from app.modules.all_models import Brand, Client, ContentProject, Organization, SourceVideo, User
    from app.modules.production.store import HostedJobStore

    where = {}
    for org_name, names in (("nova", ("acme", "bolt")), ("rival", ("core",))):
        org = uuid.uuid4()
        with global_session() as s:
            s.add(User(email=f"{org_name}@example.com", name=org_name))
        for i, name in enumerate(names):
            with tenant_session(org) as s:
                if i == 0:
                    s.add(Organization(id=org, name=org_name, slug=org_name))
                    s.flush()
                c = Client(name=name)
                s.add(c)
                s.flush()
                b = Brand(client_id=c.id, name=name)
                s.add(b)
                s.flush()
                p = ContentProject(client_id=c.id, brand_id=b.id, name=name)
                s.add(p)
                s.flush()
                where[name] = (org, c.id, p.id)

    def source(client="acme", **fields):
        org, c, p = where[client]
        meta = fields.pop("meta", {})
        with tenant_session(org) as s:
            v = SourceVideo(client_id=c, project_id=p, origin=fields.pop("source_type", "upload"),
                            origin_name=fields.pop("source", "a.mp4"), title=fields.pop("title", None), engine_meta=meta,
                            engine_files=fields)
            s.add(v)
            s.flush()
            return v.id.hex
    return SimpleNamespace(store=lambda c="acme": HostedJobStore(*where[c]), source=source)


try:
    from pg import database, db  # noqa: F401
    HOSTED = [pytest.param("hosted")]
except pytest.skip.Exception:
    HOSTED = [pytest.param("hosted", marks=pytest.mark.skip(reason="TEST_DATABASE_URL is not set"))]


@pytest.fixture(params=["local", *HOSTED])
def edition(request, tmp_path):
    """(store, a function that adds a source video) for each edition."""
    if request.param == "local":
        store = JobStore(tmp_path / "jobs.sqlite3")
        return SimpleNamespace(name="local", store=store, source=lambda **f: store.create(
            "source", **{"source_type": "upload", "source": "a.mp4", **f}))
    w = request.getfixturevalue("hosted_world")
    return SimpleNamespace(name="hosted", store=w.store(), source=w.source)


def clip(store, parent, start=1.5, **f):
    return store.create("clip", **{"parent_id": parent, "source_type": "upload", "source": "a.mp4", "raw_path": "/x/a.mp4",
                                   "start_s": start, "end_s": start + 10, "score": 0.25, "title": "T",
                                   "meta": {"format": "square"}, **f})


# ---------------------------------------------------------------- the same answers from both
def test_rows_look_the_same(edition):
    st, src = edition.store, edition.source(title="Talk", raw_path="/x/a.mp4", meta={"options": {"clips": 2}})
    cid = clip(st, src)
    assert st.get(src) | {"id": 0, "created_at": 0, "updated_at": 0} == {
        "id": 0, "parent_id": None, "kind": "source", "source_type": "upload", "source": "a.mp4", "raw_path": "/x/a.mp4",
        "start_s": None, "end_s": None, "score": None, "output_path": None, "title": "Talk", "status": "queued",
        "error": None, "meta": {"options": {"clips": 2}}, "created_at": 0, "updated_at": 0}
    assert st.get(cid) | {"id": 0, "created_at": 0, "updated_at": 0} == {
        "id": 0, "parent_id": src, "kind": "clip", "source_type": "upload", "source": "a.mp4", "raw_path": "/x/a.mp4",
        "start_s": 1.5, "end_s": 11.5, "score": 0.25, "output_path": None, "title": "T", "status": "queued",
        "error": None, "meta": {"format": "square"}, "created_at": 0, "updated_at": 0}
    assert st.get("missing") is None and st.get(uuid.uuid4().hex) is None and st.children("missing") == []


def test_updates_merge_notes_and_keep_the_rest(edition):
    st, src = edition.store, edition.source()
    cid = clip(st, src)
    before = st.get(cid)["updated_at"]
    st.update(cid, output_path="/x/out.mp4", score=88.0, meta={"a": 1, "llm_error": None})
    st.update(cid, meta={"b": {"1": [1, 2]}, "a": 2})
    got = st.get(cid)
    assert got["meta"] == {"format": "square", "a": 2, "llm_error": None, "b": {"1": [1, 2]}}
    assert (got["raw_path"], got["output_path"], got["score"]) == ("/x/a.mp4", "/x/out.mp4", 88.0)
    assert got["updated_at"] > before
    st.update("missing", title="x")  # nothing to change, and no error
    st.fail(cid, "x" * 3000)
    assert (st.get(cid)["status"], len(st.get(cid)["error"])) == ("failed", 2000)


def test_only_one_caller_wins_a_transition(edition):
    st = edition.store
    cid = clip(st, edition.source())
    gate = threading.Barrier(6)

    def go(_):
        gate.wait()
        return st.transition(cid, ("queued", "failed"), "rendering")
    with ThreadPoolExecutor(6) as pool:
        assert sorted(pool.map(go, range(6))) == [False] * 5 + [True]
    assert not st.transition(cid, "queued", "rendering") and st.transition(cid, "rendering", "awaiting_approval", title="N")
    assert (st.get(cid)["status"], st.get(cid)["title"]) == ("awaiting_approval", "N")
    assert not st.transition("missing", "queued", "done")


def test_writers_do_not_lose_each_others_notes(edition):
    st = edition.store
    cid = clip(st, edition.source())
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: st.update(cid, meta={f"k{i}": i}), range(24)))
    assert {k: v for k, v in st.get(cid)["meta"].items() if k != "format"} == {f"k{i}": i for i in range(24)}


def test_lists_and_their_order(edition):
    st, src, other = edition.store, edition.source(), edition.source()
    late, early, elsewhere = clip(st, src, 50), clip(st, src, 5), clip(st, other)
    assert [c["id"] for c in st.children(src)] == [early, late]
    assert [s["id"] for s in st.list_sources()] == [other, src] and len(st.list_sources(1)) == 1
    st.update(late, status="published")
    st.update(elsewhere, status="published")
    st.update(late, title="again")
    assert [c["id"] for c in st.by_status("published")] == [elsewhere, late]
    st.update(src, status="failed")
    assert [s["id"] for s in st.by_status("failed", kind="source")] == [src] and st.by_status("failed") == []


def engine_context(store, tmp_path, dispatched=None, **prefs):
    folder = tmp_path / uuid.uuid4().hex
    settings = get_settings().model_copy(update={"data_dir": folder, "db_path": None})
    settings.ensure_dirs()
    return context.EngineContext(settings, store, prefs, lambda task, job: (dispatched if dispatched is not None else []).append((task, job)))


def test_a_video_becomes_clips_on_both(edition, tmp_path, sample_video, monkeypatch):
    """The real engine: find the moments, transcribe nothing, render, and end up ready for review."""
    queue = []
    ctx = engine_context(edition.store, tmp_path, queue)
    src = edition.source(raw_path=str(sample_video), title="Talk",
                         meta={"options": {"clips": 1, "clip_seconds": 15, "captions": False, "hook": False, "formats": ["vertical"],
                                           "tease": False, "replay": False, "jump_cuts": False, "zoom": False}})
    with context.use(ctx):
        clips = pipeline.ingest_source(src)
        assert queue == [("render_clip_task", clips[0])]
        out = pipeline.render_clip(clips[0])
    row = edition.store.get(clips[0])
    assert out and out.is_relative_to(ctx.settings.data_dir) and out.stat().st_size > 10_000
    assert row["status"] == "awaiting_approval" and row["output_path"] == str(out), row["error"]
    assert row["start_s"] <= 50 <= row["end_s"]  # the loud part of the sample
    stages = {s["key"]: s["state"] for s in row["meta"]["progress"]["stages"]}
    assert stages["render"] == stages["finish"] == "done" and edition.store.get(src)["status"] == "done"


# ---------------------------------------------------------------- only in the hosted edition
@pytest.mark.parametrize("_", HOSTED)
def test_a_store_never_reaches_another_client(_, hosted_world):
    acme, bolt, core = (hosted_world.store(c) for c in ("acme", "bolt", "core"))
    src = hosted_world.source("acme")
    cid = clip(acme, src)
    acme.update(cid, status="published")
    for other in (bolt, core):
        assert other.get(src) is None and other.get(cid) is None and other.children(src) == []
        assert other.by_status("published") == [] and other.list_sources() == []
        assert not other.transition(cid, "published", "failed")
        other.update(cid, title="stolen")
        with pytest.raises(Exception, match="foreign key|violates"):
            clip(other, src)
    assert acme.get(cid)["title"] == "T"


@pytest.mark.parametrize("_", HOSTED)
def test_values_postgres_would_refuse(_, hosted_world):
    st = hosted_world.store()
    cid = clip(st, hosted_world.source(), meta={"x": float("nan"), "t": "a\x00b"})
    st.update(cid, title="a\x00b", meta={"y": [float("inf")]})
    assert st.get(cid)["title"] == "ab" and st.get(cid)["meta"] == {"x": None, "t": "ab", "y": [None]}
    with pytest.raises(ValueError):
        st.update(cid, org_id="x")
    with pytest.raises(ValueError):
        st.create("source")


@pytest.mark.parametrize("_", HOSTED)
def test_product_status_follows_the_engine(_, hosted_world, db):
    from web import sql

    st, src = hosted_world.store(), hosted_world.source()
    cid = clip(st, src)
    for engine, product in (("rendering", "rendering"), ("awaiting_approval", "ready"), ("failed", "failed"), ("queued", "queued")):
        st.update(cid, status=engine)
        assert sql(db, "SELECT render_status FROM clips") == [(product,)]
    for engine, product in (("analyzing", "processing"), ("done", "ready"), ("failed", "failed")):
        st.update(src, status=engine)
        assert sql(db, "SELECT status FROM source_videos") == [(product,)]


# ---------------------------------------------------------------- the seam itself
def test_everything_the_engine_uses_comes_from_the_context(tmp_path):
    from app.services import learning
    from app.utils import auth_helpers, campaigns

    a, b = (engine_context(JobStore(tmp_path / f"{n}.sqlite3"), tmp_path, watermark=f"@{n}") for n in "ab")
    local = get_settings().data_dir

    def look():
        return (get_store().path.name, runtime_settings.load()["watermark"], get_settings().data_dir,
                learning._path().parent, auth_helpers._fb_path().parent.parent, campaigns._path().parent)
    with context.use(a):
        seen_a = look()
        with context.use(b):
            seen_b = look()
        assert look() == seen_a
    for ctx, seen, n in ((a, seen_a, "a"), (b, seen_b, "b")):
        assert seen == (f"{n}.sqlite3", f"@{n}", *[ctx.settings.data_dir] * 4)
    assert look() == ("jobs.sqlite3", "", *[local] * 4)


def test_threads_keep_the_context_of_their_job(tmp_path):
    ctx, seen = engine_context(JobStore(tmp_path / "a.sqlite3"), tmp_path), []
    with context.use(ctx):
        threads = [threading.Thread(target=f) for f in (lambda: seen.append(context._context.get()),
                                                        context.carry(lambda: seen.append(context._context.get())))]
        for t in threads:
            t.start()
            t.join()
    assert seen == [None, ctx]


def test_the_engine_starts_no_thread_without_the_context():
    """A thread or pool in the engine must use carry(). The pools in _pool() belong to the local edition."""
    root = Path(pipeline.__file__).parent
    for f in [root / "pipeline.py", *root.glob("services/*.py"), *root.glob("utils/*.py")]:
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if re.search(r"Thread\(target=|ThreadPoolExecutor\(|ProcessPoolExecutor\(|\.submit\(", line):
                assert "carry(" in line or f.name == "pipeline.py" and re.search(r"_pools\[|pool\.submit\(fn, job_id\)", line), f"{f}:{n}"


def test_the_hosted_edition_never_falls_back_to_shared_files(monkeypatch, tmp_path):
    monkeypatch.setattr(context, "_required", False)
    context.require_context()
    for use in (get_store, runtime_settings.load, lambda: pipeline._dispatch("render_clip_task", "x"),
                lambda: progress.start("x", [])):
        with pytest.raises(context.NoEngineContext):
            use()
    with context.use(engine_context(JobStore(tmp_path / "a.sqlite3"), tmp_path)):
        assert get_store().path.name == "a.sqlite3"
