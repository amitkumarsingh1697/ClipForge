"""W-2: videos from Google Drive, with a permission that opens nothing but the picked files."""
import json
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pg import ROOT, database, db  # noqa: F401
from test_social import double, double_url, world  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app.config import get_settings
from app.core import storage as st
from app.modules.content.models import SourceVideo
from app.modules.drive import google, service
from app.modules.production import run
from app.modules.social.platforms import base


@pytest.fixture
def world_and_storage(storage, world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(google.time, "sleep", lambda s: None)
    return world


@pytest.fixture
def studio(world_and_storage, agency):  # noqa: F811
    boss = agency()
    c = client(boss, "Acme")
    boss.ok("PATCH", f"/clients/{c}", rights_attested=True)
    brand = boss.ok("POST", f"/clients/{c}/brands", name="Acme")["id"]
    boss.project = boss.ok("POST", "/projects", brand_id=brand, name="Talks")["id"]
    boss.client_id = c
    return boss


def agree(p, login="mia", project=None, **body):
    """Go to Google, agree and come back. Returns the answer's parameters."""
    url = p.ok("POST", f"/projects/{project or p.project}/drive", **body)["url"]
    q = parse_qs(urlsplit(url).query)
    assert q["scope"] == ["https://www.googleapis.com/auth/drive.file"]  # nothing wider, and nothing of YouTube
    r = httpx.get(f"{url}&login={login}")
    assert r.headers["location"].startswith("https://app.clipforge.test/drive?")
    return {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}


def open_window(p, login="mia", **more):
    return p.ok("POST", "/drive/finish", **agree(p, login, **more))


def pick(w, window, *ids):
    base_url = get_settings().platforms_test_url
    httpx.get(f"{base_url}/docs.google.com/picked", params={"ids": ",".join(ids), "token": window["token"], "app": window["app_id"]})


def add(p, *ids):
    return p.ok("POST", f"/projects/{p.project}/drive/files", file_ids=list(ids))


def test_picked_files_become_videos_of_the_project(studio, world, db):  # noqa: F811
    window = open_window(studio)
    assert window["email"] == "mia@gmail.com" and window["project"] == "Talks" and window["app_id"] == "123456"
    assert window["back"].endswith(f"/projects/{studio.project}")
    talk = double.add_to_drive("mia", "Talk.MP4", b"x" * 1000)
    clip = double.add_to_drive("mia", "no ending", b"y" * 10, "video/quicktime")
    pick(world, window, talk, clip)
    r = add(studio, talk, clip, talk)
    assert len(r["source_ids"]) == 2 and r["refused"] == []
    found = {v["file_name"]: v for v in studio.get("/sources")["items"]}
    assert found["Talk.MP4"]["title"] == "Talk" and found["Talk.MP4"]["job"]["status"] == "queued"
    keys = {k for k, in sql(db, "SELECT object_key FROM source_videos")}
    assert sorted(k[-4:] for k in keys) == [".mov", ".mp4"]
    assert studio.get("/drive") == {"configured": True, "email": "mia@gmail.com", "test_mode": True}
    # The second time Google does not have to ask again
    url = studio.ok("POST", f"/projects/{studio.project}/drive")["url"]
    assert url.startswith("/drive?org=")
    again = studio.get(f"/projects/{studio.project}/drive")
    assert again["email"] == "mia@gmail.com"
    r = add(studio, talk)
    assert r == {"source_ids": [], "refused": [{"name": "Talk.MP4", "why": "It is in this project already."}]}


def test_a_file_that_was_not_picked_stays_closed(studio, world):  # noqa: F811
    window = open_window(studio)
    secret = double.add_to_drive("mia", "private.mp4", b"x")
    r = add(studio, secret)
    assert r["source_ids"] == [] and "not picked" in r["refused"][0]["why"]
    pick(world, {**window, "app_id": "wrong"}, secret)
    assert add(studio, secret)["source_ids"] == []


def test_what_cannot_be_used_says_why(studio, world, monkeypatch):  # noqa: F811
    window = open_window(studio)
    ids = [double.add_to_drive("mia", "notes.pdf", b"x", "application/pdf"),
           double.add_to_drive("mia", "empty.mp4", b""), double.add_to_drive("mia", "closed.mp4", b"x", can_download=False),
           double.add_to_drive("mia", "fine.mp4", b"x")]
    pick(world, window, *ids)
    r = add(studio, *ids)
    why = {x["name"]: x["why"] for x in r["refused"]}
    assert len(r["source_ids"]) == 1 and "not a video" in why["notes.pdf"] and "empty" in why["empty.mp4"]
    assert "owner" in why["closed.mp4"]
    assert code(studio("POST", f"/projects/{studio.project}/drive/files", file_ids=["../about"]))[0] == 422


@pytest.fixture
def small_plan(db):  # noqa: F811
    """All tests share the plans, so they are put back."""
    before = sql(db, "SELECT id, limits FROM plans")
    yield lambda: sql(db, "UPDATE plans SET limits = limits || '{\"storage_gb\": 0.001}'")
    for plan, limits in before:
        sql(db, "UPDATE plans SET limits = :l WHERE id = :i", l=json.dumps(limits), i=plan)


def test_the_plans_storage_counts_files_before_they_are_copied(studio, world, db, small_plan):  # noqa: F811
    window = open_window(studio)
    ids = [double.add_to_drive("mia", f"{n}.mp4", b"x" * 700_000) for n in "ab"]
    pick(world, window, *ids)
    small_plan()
    r = add(studio, *ids)
    assert len(r["source_ids"]) == 1 and "Your plan includes" in r["refused"][0]["why"]


def test_a_sign_in_is_for_one_person_and_works_once(studio, hire):  # noqa: F811
    editor = hire(studio, "ed", "editor", [studio.client_id])
    back = agree(studio)
    assert code(editor("POST", "/drive/finish", **back)) == (404, "sign_in_closed")
    studio.ok("POST", "/drive/finish", **back)
    assert code(studio("POST", "/drive/finish", **back)) == (404, "sign_in_closed")
    # Nobody gets into someone else's Drive
    assert editor.get("/drive")["email"] is None
    assert code(editor("GET", f"/projects/{studio.project}/drive")) == (409, "drive_sign_in")


def test_too_few_permissions(studio, world):  # noqa: F811
    world.scopes["mia"] = "openid"
    r = studio("POST", "/drive/finish", **agree(studio))
    assert code(r) == (422, "platform_refused") and "tick" in r.json()["error"]["message"]


def test_a_withdrawn_permission_asks_for_a_new_sign_in(studio, world, db):  # noqa: F811
    open_window(studio)
    world.revoked.add("mia")
    talk = double.add_to_drive("mia", "a.mp4", b"x")
    assert code(studio("POST", f"/projects/{studio.project}/drive/files", file_ids=[talk])) == (409, "drive_sign_in")
    assert sql(db, "SELECT count(*) FROM credentials WHERE purpose = 'drive'") == [(0,)]
    assert studio.ok("POST", f"/projects/{studio.project}/drive")["url"].startswith("http")


def test_no_secret_stays_behind(studio, hire, db):  # noqa: F811
    def left():
        return sql(db, "SELECT count(*) FROM credentials WHERE purpose = 'drive'")[0][0]
    open_window(studio)
    open_window(studio, "other", switch=True)
    assert left() == 1 and studio.get("/drive")["email"] == "other@gmail.com"
    studio.ok("DELETE", "/drive")
    assert left() == 0 and studio.get("/drive")["email"] is None
    editor = hire(studio, "ed", "editor", [studio.client_id])
    editor.project = studio.project
    open_window(editor, "ed")
    assert left() == 1
    studio.ok("DELETE", f"/members/{editor.member}")
    assert left() == 0


def test_without_googles_settings_it_says_so(studio, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GOOGLE_PICKER_KEY", "")
    get_settings.cache_clear()
    assert studio.get("/drive")["configured"] is False
    assert code(studio("POST", f"/projects/{studio.project}/drive")) == (503, "not_configured")


def test_only_the_drive_page_lets_googles_script_in(studio, browser, monkeypatch):  # noqa: F811
    from app.core import http_security

    b = browser()
    policy = b.get("/sign-in").headers["content-security-policy"]
    assert "google" not in policy and "unsafe" not in policy and "frame-src" not in policy
    for path in ("/drive/", "/drive/x", "//drive"):
        assert "unsafe" not in b.get(path).headers["content-security-policy"]
    monkeypatch.setenv("PLATFORMS_TEST_URL", "")
    get_settings.cache_clear()
    drive = dict(p.split(" ", 1) for p in http_security.drive_policy(policy).split("; "))
    assert drive["script-src"].startswith("'self' https://apis.google.com") and "unsafe" not in drive["script-src"]
    assert drive["frame-src"] == "https://docs.google.com https://drive.google.com"
    assert drive["frame-ancestors"] == "'none'" and drive["connect-src"].startswith("'self'")


# ---------------------------------------------------------------- copying
@pytest.fixture
def copy(studio, world, db, tmp_path):  # noqa: F811
    """Copies this content as a worker does. Returns what arrived."""
    window = open_window(studio)

    def go(data, change=None):
        file_id = double.add_to_drive("mia", f"{uuid.uuid4()}.mp4", data)
        pick(world, window, file_id)
        added = add(studio, file_id)
        assert added["refused"] == []
        source = added["source_ids"][0]
        org, user = sql(db, "SELECT org_id, created_by FROM source_videos WHERE id = :i", i=source)[0]
        if change:
            change(file_id)
        seen = []
        service.copy(org, user, file_id, len(data), tmp_path / "out", seen.append)
        assert seen == sorted(seen) and seen[-1] == len(data)
        return (tmp_path / "out").read_bytes()
    return go


def test_a_broken_connection_goes_on_where_it_was(copy, world):  # noqa: F811
    data = bytes(range(256)) * 20_000
    world.cut = [1_500_000, 0, 3_000_000]
    assert copy(data) == data
    assert world.calls["drive.bytes"] == 4


def test_a_changed_file_is_refused(copy, world):  # noqa: F811
    with pytest.raises(base.Refused, match="changed"):
        copy(b"abc", lambda i: world.drive[i].update(data=b"abcd"))


def test_a_refresh_happens_when_the_token_is_old(copy, studio, world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(base.Tokens, "fresh", lambda self: False)
    assert copy(b"abc") == b"abc"


def test_when_google_stays_away_the_job_can_try_later(copy, world):  # noqa: F811
    world.cut = [0] * 5
    with pytest.raises(base.Unavailable):
        copy(b"abc")


def test_a_worker_makes_clips_of_a_drive_file(studio, world, db, sample_video, tmp_path, monkeypatch):  # noqa: F811
    """The whole way with the real engine; the second attempt finds the file in storage and leaves Google alone."""
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    get_settings.cache_clear()
    from app.modules.production import jobs

    studio.ok("PATCH", f"/projects/{studio.project}", options={"clips": 1, "clip_seconds": 15, "captions": False})
    data = sample_video.read_bytes()
    window = open_window(studio)
    file_id = double.add_to_drive("mia", "talk.mp4", data)
    pick(world, window, file_id)
    source = add(studio, file_id)["source_ids"][0]
    world.revoked.add("mia")
    lease = jobs.claim("w1")
    assert run.main(str(lease.org_id), str(lease.job_id), str(lease.token)) == run.FINISHED
    v = studio.get(f"/sources/{source}")
    assert v["job"]["status"] == "failed" and "connected again" in v["error"]
    assert v["progress"][0]["state"] == "failed"

    world.revoked.clear()
    open_window(studio)
    studio.ok("POST", f"/jobs/{v['job']['id']}/retry")
    lease = jobs.claim("w1")
    assert run.main(str(lease.org_id), str(lease.job_id), str(lease.token)) == run.FINISHED
    v = studio.get(f"/sources/{source}")
    assert v["status"] == "ready", v
    assert v["progress"][0]["detail"] == "Copied from Google Drive"
    key, = sql(db, "SELECT object_key FROM source_videos")[0]
    assert st.size(key) == len(data)
    with run.tenant_session(lease.org_id) as s:
        row = s.get(SourceVideo, uuid.UUID(source))
    assert run._bring(None, row) is None
