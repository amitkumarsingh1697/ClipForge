"""O-3: live streams in the hosted edition. The watcher itself is tested in test_live.py."""
import subprocess
import time

import httpx
import pytest
from pg import database, db  # noqa: F401
from test_content import FAST, boss, brand, project, stored, work  # noqa: F401
from test_links import site  # noqa: F401
from test_live import piece, stream  # noqa: F401
from test_workspaces import agency, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app import live, pipeline
from app.config import get_settings
from app.core import filter_proxy
from app.modules.production import jobs, run
from app.services import ingest, moments

URL = "https://videos.test/channel"
DISPATCH = pipeline._dispatch


@pytest.fixture
def air(stream, monkeypatch):  # noqa: F811
    """The made-up streams of test_live.py, with the hosted edition's own queue."""
    monkeypatch.setattr(pipeline, "_dispatch", DISPATCH)
    return stream


@pytest.fixture
def studio(boss, monkeypatch):  # noqa: F811
    monkeypatch.setenv("VIDEO_LINKS", "1")
    get_settings.cache_clear()
    boss.project = project(boss, brand(boss)["id"], options=FAST | {"clip_seconds": 20})
    return boss


def begin(p, **more):
    return p.ok("POST", "/live", project_id=p.project, url=URL, **more)


def watch():
    lease = jobs.claim("test", live=True)
    assert run.main(str(lease.org_id), str(lease.job_id), str(lease.token)) == run.FINISHED


def test_moments_wait_and_become_clips(studio, air, storage, db):  # noqa: F811
    air.connections, air.loud, air.still_live = [(20, "end")], {10}, False
    made = begin(studio)
    assert made["live"] and made["title"] == "Live stream" and made["job"]["status"] == "queued"
    assert code(studio("POST", "/live", project_id=studio.project, url=URL)) == (409, "wrong_state")
    before = studio.get(f"/live/{made['id']}")
    assert before["state"] is None and before["moments"] == [] and before["pick_first"]
    assert jobs.claim("w") is None  # not for the workers that make videos
    watch()
    page = studio.get(f"/live/{made['id']}")
    assert (page["source"]["status"], page["source"]["title"], page["state"]["state"]) == ("ready", "A stream", "ended")
    assert page["state"]["watched_s"] == 200 and [e["kind"] for e in page["state"]["events"]] == ["start", "moment", "end"]
    m, = page["moments"]
    assert (m["state"], m["start_s"], m["end_s"], m["clips"]) == ("waiting", 5, 25, []) and "louder" in m["reason"]
    assert httpx.get(m["video_url"]).content[4:8] == b"ftyp"
    assert [s["id"] for s in studio.get(f"/sources?project_id={studio.project}")["items"]] == [made["id"]]  # moments are no videos of the list
    assert studio.get(f"/projects/{studio.project}")["videos"] == 1

    go = f"/moments/{m['id']}/clips"
    assert code(studio("POST", go, start_s=5, end_s=6)) == (409, "wrong_state")
    assert studio("POST", go, start_s=8, end_s=28).status_code == 202
    assert studio("POST", go, start_s=8, end_s=28).status_code == 409  # pressed twice
    assert studio("DELETE", f"/moments/{m['id']}").status_code == 409
    work()
    m, = studio.get(f"/live/{made['id']}")["moments"]
    clip, = m["clips"]
    assert (m["state"], clip["render_status"], clip["start_s"], clip["end_s"]) == ("made", "ready", 8, 28)
    assert studio.get(f"/clips?project_id={studio.project}")["items"][0]["title"].startswith("A stream #1")
    # Its clip can be edited like any other, also past the part that was chosen
    studio.ok("POST", f"/clips/{clip['id']}/versions", base_version=1, start_s=2, end_s=30)
    work()
    assert studio.get(f"/clips/{clip['id']}")["render_status"] == "ready"
    assert sql(db, "SELECT sum(quantity) FROM usage_records WHERE metric = 'processing_seconds'")[0][0] == 200
    # Deleting the stream takes all of it along
    assert studio("DELETE", f"/sources/{made['id']}").status_code == 204
    jobs.remove_unused_files()
    assert sql(db, "SELECT count(*) FROM source_videos")[0][0] == 0 == len(stored(storage))


def test_clips_at_once_and_dropping(studio, air, storage):  # noqa: F811
    air.connections, air.loud, air.still_live = [(20, "end")], {10}, False
    made = begin(studio, pick_first=False, title="My show")
    watch()
    m, = studio.get(f"/live/{made['id']}")["moments"]
    assert m["state"] == "made" and len(m["clips"]) == 1 and m["clips"][0]["title"].startswith("My show")
    assert work() == 1

    air.connections, air.loud, air.n = [(20, "end")], {30}, 0
    other = begin(studio)
    watch()
    m, = studio.get(f"/live/{other['id']}")["moments"]
    n = len(stored(storage))
    assert studio("DELETE", f"/moments/{m['id']}").status_code == 204
    jobs.remove_unused_files()
    assert studio.get(f"/live/{other['id']}")["moments"] == [] and len(stored(storage)) == n - 1


def test_marking_and_stopping(studio, air):  # noqa: F811
    air.connections = [(100, "stall")]
    made = begin(studio)
    assert code(studio("POST", f"/live/{made['id']}/mark")) == (409, "wrong_state")

    def person_acts():
        if air.n == 20:
            assert studio("POST", f"/live/{made['id']}/mark").status_code == 202
        if air.n == 30:
            studio.ok("POST", f"/jobs/{studio.get('/live/' + made['id'])['source']['job']['id']}/cancel")
    air.each = person_acts
    was, live_time = time.time, live.time.time
    from app.modules.content import live as streams
    streams.time.time = live_time  # the watcher's clock runs faster here
    try:
        watch()
    finally:
        streams.time.time = was
    page = studio.get(f"/live/{made['id']}")
    assert page["source"]["job"]["status"] == "succeeded" and page["stopping"]
    assert page["state"]["events"][-1]["text"] == "You stopped watching"
    assert "you marked it" in page["moments"][-1]["reason"]


def test_a_problem_keeps_the_moments_and_retry_goes_on(studio, air, db):  # noqa: F811
    air.connections, air.loud = [(20, "lost")] + [(0, "refused")] * 100, {10}
    made = begin(studio)
    watch()
    page = studio.get(f"/live/{made['id']}")
    assert page["source"]["status"] == "failed" and "did not come back" in page["source"]["error"] and len(page["moments"]) == 1
    air.connections, air.still_live = [(10, "end")], False
    studio.ok("POST", f"/jobs/{page['source']['job']['id']}/retry")
    watch()
    page = studio.get(f"/live/{made['id']}")
    assert page["source"]["status"] == "ready" and page["state"]["watched_s"] == 300 and page["state"]["missed_s"] >= 600
    assert sql(db, "SELECT sum(quantity) FROM usage_records WHERE metric = 'processing_seconds'")[0][0] == 300  # nothing twice


def test_a_stream_that_is_over_becomes_a_video(studio, air, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ingest, "probe_url", lambda src: {"title": "Last night", "live_status": "was_live"})
    made = begin(studio)
    watch()
    now = studio.get(f"/sources/{made['id']}")
    assert not now["live"] and (now["status"], now["title"], now["job"]["status"]) == ("pending", "Last night", "queued")
    assert studio("GET", f"/live/{made['id']}").status_code == 404
    lease = jobs.claim("w")
    with run.tenant_session(lease.org_id) as s:
        assert s.get(run.Job, lease.job_id).kind == "ingest"


def test_two_streams_at_most(studio, air):  # noqa: F811
    for n in range(3):
        studio.ok("POST", "/live", project_id=studio.project, url=f"{URL}/{n}")
    assert jobs.claim("a", live=True) and jobs.claim("b", live=True) and jobs.claim("c", live=True) is None


def test_others_see_nothing_of_it(studio, air, agency):  # noqa: F811
    air.connections, air.loud, air.still_live = [(20, "end")], {10}, False
    made = begin(studio)
    watch()
    m = studio.get(f"/live/{made['id']}")["moments"][0]["id"]
    rival = agency("rival")
    for how, path, body in (("GET", f"/live/{made['id']}", {}), ("POST", f"/live/{made['id']}/mark", {}),
                            ("POST", f"/moments/{m}/clips", {"start_s": 5, "end_s": 25}), ("DELETE", f"/moments/{m}", {})):
        assert rival(how, path, **body).status_code == 404, path
    assert studio("GET", f"/live/{m}").status_code == 404 and studio("DELETE", f"/moments/{made['id']}").status_code == 404


def test_off_unless_switched_on(studio, monkeypatch):
    monkeypatch.setenv("VIDEO_LINKS", "0")
    get_settings.cache_clear()
    assert code(studio("POST", "/live", project_id=studio.project, url=URL)) == (503, "not_configured")


# ---------------------------------------------------------------- the recorder's way out
def test_the_recorder_reaches_public_addresses_only(site, tmp_path, monkeypatch):  # noqa: F811
    folder, port = site
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=10:d=30", "-f", "lavfi", "-i", "sine=d=30",
                    "-pix_fmt", "yuv420p", "-g", "10", "-c:a", "aac", "-shortest", "-hls_time", "5", "-hls_playlist_type", "vod",
                    str(folder / "a.m3u8")], check=True)
    inside = (folder / "a.m3u8").read_text().replace("a0.ts", f"http://127.0.0.1:{port}/a0.ts")
    (folder / "b.m3u8").write_text("\n".join(x for x in inside.splitlines() if not x.startswith("a")))

    def record(name):
        buf = moments.RollingBuffer([f"http://videos.test/{name}"], {}, tmp_path / name, segment_s=5)
        until = time.time() + 40
        while buf.running and time.time() < until:
            time.sleep(0.2)
        buf.poll()
        buf.stop()
        return buf.total_s
    with filter_proxy.running() as proxy:
        monkeypatch.setenv("FETCH_PROXY", proxy)
        get_settings.cache_clear()
        assert 25 < record("a.m3u8") < 35
        assert ingest.playlist_ended("http://videos.test/a.m3u8")
        assert record("b.m3u8") == 0  # its piece is on this computer
    get_settings.cache_clear()
