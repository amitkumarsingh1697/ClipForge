"""F-8: jobs survive killed workers, and nothing is lost or done twice. Uses real worker processes and real videos."""
import os
import signal
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from pg import ROOT, database, db  # noqa: F401
from test_engine_contract import hosted_world  # noqa: F401
from web import s3_server, sql, storage  # noqa: F401

from app.config import get_settings
from app.core import storage as st
from app.core.tenancy import tenant_session
from app.modules.all_models import Job
from app.modules.production import files, jobs, run
from app.modules.production.store import HostedJobStore
from scripts.set_plan import set_plan

FAST = {"clips": 2, "clip_seconds": 15, "captions": False, "hook": False, "formats": ["vertical"], "tease": False,
        "replay": False, "jump_cuts": False, "zoom": False, "beat": False}


@pytest.fixture
def farm(hosted_world, storage, db, tmp_path, monkeypatch, sample_video):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")  # no speech model: these videos have no speech
    get_settings.cache_clear()
    started = []

    class Farm:
        world = hosted_world

        def add(self, client="acme", path=sample_video, **options):
            """An uploaded video with its job, as the API leaves them. Returns the source's id."""
            org, client_id, _ = key = self.ids(client)
            object_key = st.new_key(org, client_id, "source", ".mp4")
            st.put(object_key, path, "video/mp4")
            src = uuid.UUID(hosted_world.source(client, title="Talk", meta={"options": {**FAST, **options}}))
            sql(db, "UPDATE source_videos SET object_key = :k, bytes = :b WHERE id = :i", k=object_key,
                b=path.stat().st_size, i=src)
            with tenant_session(org) as s:
                jobs.enqueue(s, "ingest", client_id, src)
            assert key
            return src

        def ids(self, client):
            store = hosted_world.store(client)
            return store.org_id, store.client_id, store.project_id

        def worker(self):
            p = subprocess.Popen([sys.executable, "-m", "app.modules.production.worker"], start_new_session=True)
            started.append(p)
            return p

        def jobs(self, columns="kind, status, attempt"):
            return [tuple(r) for r in sql(db, f"SELECT {columns} FROM processing_jobs ORDER BY kind, created_at, id")]

        def wait(self, condition, seconds=150):
            end = time.time() + seconds
            while not condition():
                assert time.time() < end, self.jobs("kind, status, attempt, error")
                time.sleep(0.1)

        def finished(self):
            return all(s not in ("queued", "running") for (s,) in self.jobs("status"))

        def one(self):
            """Claim and run one job in this process, without a worker around it."""
            lease = jobs.claim("test")
            return lease, run.main(str(lease.org_id), str(lease.job_id), str(lease.token))

        def objects(self):
            s3, bucket = storage
            return sorted(o["Key"] for o in s3.list_objects_v2(Bucket=bucket).get("Contents", []))
    monkeypatch.setattr(run, "SECRETS", ())  # one() runs in the test's own process
    monkeypatch.setattr("app.engine.context._required", False)
    yield Farm()
    for p in started:
        if p.poll() is None:
            p.kill()
        p.wait()


def children(pid):
    out = subprocess.run(["ps", "-wweo", "pid=,ppid=,args="], capture_output=True, text=True).stdout
    rows = [(int(a), int(b), c) for a, b, c in (x.split(None, 2) for x in out.splitlines())]
    found, todo = [], [pid]
    while todo:
        parent = todo.pop()
        for p, pp, args in rows:
            if pp == parent:
                found.append((p, args))
                todo.append(p)
    return found


def alive(pid):
    try:
        return "Z" not in open(f"/proc/{pid}/stat").read().split(")")[1].split()[0]
    except FileNotFoundError:
        return False


# ---------------------------------------------------------------- the acceptance test
def test_killing_a_worker_mid_render_loses_and_doubles_nothing(farm, db):
    farm.add()
    first = farm.worker()
    farm.wait(lambda: any("ffmpeg" in a and "libx264" in a for _, a in children(first.pid)) and
              ("render", "running", 1) in farm.jobs())
    family = [p for p, _ in children(first.pid)]
    os.kill(first.pid, signal.SIGKILL)  # only the worker, as when the machine runs out of memory
    farm.wait(lambda: not any(alive(p) for p in family), 10)  # what it started stops by itself
    assert ("render", "running", 1) in farm.jobs()  # nobody was there to say so

    sql(db, "UPDATE processing_jobs SET lease_until = now() - interval '1 second' WHERE status = 'running'")
    sql(db, "UPDATE processing_jobs SET run_after = now()")
    second = farm.worker()
    farm.wait(lambda: ("render", "queued", 1) in farm.jobs())
    sql(db, "UPDATE processing_jobs SET run_after = now()")  # don't wait out the pause before the second try
    farm.wait(farm.finished)
    assert farm.jobs() == [("ingest", "succeeded", 1), *sorted([("render", "succeeded", 1), ("render", "succeeded", 2)])] or \
        farm.jobs() == [("ingest", "succeeded", 1), ("render", "succeeded", 2), ("render", "succeeded", 1)]
    assert [tuple(r) for r in sql(db, "SELECT version, count(*) FROM clip_versions GROUP BY version")] == [(1, 2)]
    assert sql(db, "SELECT render_status, engine_status, count(*), count(current_version_id) FROM clips GROUP BY 1, 2") \
        == [("ready", "awaiting_approval", 2, 2)]
    keys = [k for (k,) in sql(db, "SELECT unnest(ARRAY[video_key, cover_key]) FROM clip_versions "
                                  "UNION ALL SELECT unnest(ARRAY[work_key, strip_key]) FROM clips")]
    assert sorted(k for k in farm.objects() if "/result/" in k) == sorted(k for k in keys if k)

    second.send_signal(signal.SIGTERM)
    assert second.wait(10) == 0
    assert not list((get_settings().work_dir / "jobs").glob("*")) or len(list((get_settings().work_dir / "jobs").glob("*"))) == 1


# ---------------------------------------------------------------- one attempt at a time
def test_finding_moments_again_does_not_double_the_clips(farm, db, monkeypatch):
    farm.add()
    real = jobs.succeed
    monkeypatch.setattr(jobs, "succeed", lambda *a: 1 / 0)  # stop at the very last step
    lease = jobs.claim("a")
    with pytest.raises(ZeroDivisionError):
        run.main(str(lease.org_id), str(lease.job_id), str(lease.token))
    assert sql(db, "SELECT count(*) FROM clips")[0][0] >= 1 and farm.jobs() == [("ingest", "running", 1)]
    made = sql(db, "SELECT count(*) FROM clips")
    monkeypatch.setattr(jobs, "succeed", real)
    jobs.give_back(lease)
    sql(db, "UPDATE processing_jobs SET run_after = now()")
    farm.one()
    assert sql(db, "SELECT count(*) FROM clips") == made
    assert farm.jobs() == [("ingest", "succeeded", 2)] + [("render", "queued", 0)] * made[0][0]


def test_a_worker_that_was_replaced_writes_nothing(farm, db):
    src = farm.add()
    old = jobs.claim("slow")
    sql(db, "UPDATE processing_jobs SET lease_until = now() - interval '1 second'")
    assert jobs.recover() == 1 and jobs.recover() == 0
    sql(db, "UPDATE processing_jobs SET run_after = now()")
    new = jobs.claim("fast")
    assert new.job_id == old.job_id and new.token != old.token
    store = HostedJobStore(*farm.ids("acme"), lease=old)
    for write in (lambda: store.update(src.hex, title="old"), lambda: store.transition(src.hex, "queued", "done"),
                  lambda: store.create("clip", parent_id=src.hex, start_s=0, end_s=1),
                  lambda: jobs.fail(old, "x", "x"), lambda: jobs.give_back(old), lambda: jobs.cancelled(old)):
        with pytest.raises(jobs.LeaseLost):
            write()
    assert jobs.heartbeat(old) == "lost" and jobs.heartbeat(new) == "ok"
    assert run.main(str(old.org_id), str(old.job_id), str(old.token)) == run.LOST
    assert sql(db, "SELECT title FROM source_videos") == [("Talk",)] and sql(db, "SELECT count(*) FROM clips") == [(0,)]


def test_a_job_is_given_out_once_and_fairly(farm, db):
    for _ in range(4):
        farm.add("acme")
    farm.add("core")  # another agency, last in line
    for name in ("acme", "core"):  # the plans' own limit on parallel jobs is in test_plans.py
        set_plan(db.migrator, farm.ids(name)[0], "enterprise")
    first = jobs.claim("w")
    second = jobs.claim("w")
    assert first.org_id == farm.ids("acme")[0] and second.org_id == farm.ids("core")[0]
    with ThreadPoolExecutor(8) as pool:
        got = [x for x in pool.map(lambda _: jobs.claim("w"), range(8)) if x]
    assert len({x.job_id for x in (first, second, *got)}) == 5 == 2 + len(got)


def test_it_gives_up_after_three_attempts_and_can_be_retried(farm, db):
    src = farm.add()
    for n in range(1, 4):
        sql(db, "UPDATE processing_jobs SET run_after = now()")
        lease = jobs.claim("w")
        jobs.give_back(lease)
        assert farm.jobs() == [("ingest", "queued" if n < 3 else "failed", n)]
    assert jobs.claim("w") is None
    assert sql(db, "SELECT status, error FROM source_videos") == [("failed", jobs.STOPPED)]
    with tenant_session(farm.ids("acme")[0]) as s:
        jobs.enqueue(s, "ingest", farm.ids("acme")[1], src)  # the same work is still one job
        assert s.query(Job).count() == 1


def test_a_restart_of_the_server_is_not_a_failed_attempt(farm):
    farm.add()
    p = farm.worker()
    farm.wait(lambda: farm.jobs() == [("ingest", "running", 1)] and children(p.pid))
    p.send_signal(signal.SIGTERM)
    assert p.wait(15) == 0
    assert farm.jobs() == [("ingest", "queued", 0)]


def test_cancelling_a_running_job(farm, db, monkeypatch):
    farm.add()
    from app.modules.production import worker

    monkeypatch.setattr(worker, "BEAT_S", 0.2)
    lease = jobs.claim("w")
    sql(db, "UPDATE processing_jobs SET cancel_requested = true")
    worker.Worker().work(lease)
    assert farm.jobs() == [("ingest", "cancelled", 1)]
    assert sql(db, "SELECT status, error FROM source_videos") == [("failed", "Cancelled.")]


def test_a_job_that_hangs_is_stopped(farm, monkeypatch):
    from app.modules.production import worker

    farm.add()
    monkeypatch.setenv("JOB_TIMEOUT_MIN", "0")
    get_settings.cache_clear()
    worker.Worker().work(jobs.claim("w"))
    assert farm.jobs() == [("ingest", "queued", 1)]


# ---------------------------------------------------------------- files from strangers
@pytest.mark.parametrize("content", [
    b"#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nfile:///etc/passwd\n#EXT-X-ENDLIST\n",
    b"#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nhttp://169.254.169.254/latest/meta-data/\n#EXT-X-ENDLIST\n",
    b"ffconcat version 1.0\nfile /etc/passwd\n", b"just text", b"\x00" * 5000])
def test_playlists_and_other_files_are_refused(farm, db, tmp_path, content):
    f = tmp_path / "video.mp4"
    f.write_bytes(content)
    farm.add(path=f)
    assert farm.one()[1] == run.FINISHED
    assert farm.jobs("status, attempt, error_code") == [("failed", 1, "no_video")]  # trying again would not help
    assert sql(db, "SELECT status, error FROM source_videos") == [("failed", "This file has no video in it.")]


def test_very_long_videos_are_refused(farm, monkeypatch):
    monkeypatch.setenv("HOSTED_MAX_VIDEO_HOURS", "0")
    get_settings.cache_clear()
    farm.add()
    farm.one()
    assert farm.jobs("status, error_code") == [("failed", "bad_length")]


def test_the_engine_gets_no_secrets_in_its_environment(farm):
    farm.add()
    lease = jobs.claim("w")
    code = ("import os, sys\nfrom app.modules.production import run\n"
            "run.ingest = lambda *a: print('LEFT', sorted(k for k in run.SECRETS if k in os.environ), 'DATABASE_URL' in run.SECRETS)\n"
            "sys.exit(run.main(*sys.argv[1:]))")
    r = subprocess.run([sys.executable, "-c", code, str(lease.org_id), str(lease.job_id), str(lease.token)],
                       capture_output=True, text=True)
    assert "LEFT [] True" in r.stdout, r.stderr


def test_no_secret_is_forgotten():
    """Whoever adds a secret to the settings adds it to run.SECRETS too."""
    from app.config import Settings

    of_the_local_edition = {"api_token", "telegram_bot_token", "telegram_webhook_secret", "youtube_client_secrets", "instagram_access_token", "instagram_app_secret"}
    seen_by_browsers = {"google_picker_key"}
    secret = {n for n in Settings.model_fields if any(x in n for x in ("secret", "token", "password", "_key", "database_url", "mail_url"))}
    harmless = {"tiktok_client_key", "razorpay_key_id", "password_breach_check"}
    assert {n.upper() for n in secret - of_the_local_edition - seen_by_browsers - harmless} <= set(run.SECRETS)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux only")
def test_what_opens_the_videos_cannot_read_the_worker(tmp_path):
    """Run as another user than root, a program can't read the environment of a process that hides it."""
    code = ("import ctypes, sys, time\nfrom app.core.running import hide_memory\nhide_memory()\n"
            "print(ctypes.CDLL(None).prctl(3, 0, 0, 0, 0), flush=True)\ntime.sleep(30)")
    p = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "0\n"
        if os.getuid():
            with pytest.raises(PermissionError):
                open(f"/proc/{p.pid}/environ").read()
    finally:
        p.kill()
        p.wait()


def test_a_download_that_was_killed_leaves_nothing(storage, tmp_path, monkeypatch):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    get_settings.cache_clear()
    token = uuid.uuid4()
    files.scratch(token).mkdir(parents=True)

    def killed(key, path):
        path.write_bytes(b"half")
        raise SystemExit  # as after SIGKILL, nothing more of the job runs
    with pytest.raises(SystemExit):
        files.source("a/1.mp4", 100, files.scratch(token), killed)
    files.remove_scratch(token)  # by the worker
    assert [p for p in (tmp_path / "work").rglob("*") if p.is_file()] == []


def test_sources_are_kept_for_the_next_job_up_to_a_limit(storage, tmp_path, monkeypatch):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("SOURCE_CACHE_GB", "0")
    get_settings.cache_clear()
    (tmp_path / "v").write_bytes(b"x" * 100)
    fetched, real = [], st.fetch
    monkeypatch.setattr(st, "fetch", lambda k, p: fetched.append(k) or real(k, p))
    for k in ("a/1.mp4", "a/2.mp4"):
        st.put(k, tmp_path / "v", "video/mp4")
    folder = tmp_path / "job"
    folder.mkdir()
    one = files.source("a/1.mp4", 100, folder)
    one.unlink()
    files.source("a/1.mp4", 100, folder)
    assert fetched == ["a/1.mp4"]
    files.source("a/2.mp4", 100, folder)  # over the limit: the first makes room, but the job that uses it keeps its own
    assert [p.name for p in (tmp_path / "work" / "sources").iterdir()] == ["2.mp4"] and one.read_bytes() == b"x" * 100
