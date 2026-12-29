"""F-10: an uploaded video becomes clips in its client's brand, through the API."""
import struct
import subprocess
import uuid
import zlib

import pytest
from pg import database, db  # noqa: F401
from test_uploads import begin, send
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

import httpx

from app.config import get_settings
from app.core.tenancy import tenant_session
from app.modules.ai_gateway import service as ai
from app.modules.content import service as content
from app.modules.production import jobs, run
from app.modules.uploads import service as uploads

FAST = {"clips": 1, "clip_seconds": 15, "captions": False, "hook": True, "tease": False, "replay": False,
        "jump_cuts": False, "zoom": False, "beat": False, "cover_intro": False}


def png(color, w=200, h=100):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\0" + bytes(color) * w) * h)) + chunk(b"IEND", b""))


@pytest.fixture
def boss(storage, agency, tmp_path, monkeypatch):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr(run, "SECRETS", ())  # jobs run in the test's own process here
    get_settings.cache_clear()
    b = agency()
    b.client = client(b, "Acme", rights_attested=True)
    return b


def brand(p, name="Main", client_id=None, **more):
    return p.ok("POST", f"/clients/{client_id or p.client}/brands", name=name, **more)


def logo(p, brand_id, data, content_type="image/png"):
    return p.c.put(f"/api/v1/orgs/{p.org}/brands/{brand_id}/logo", content=data, headers={"Content-Type": content_type})


def project(p, brand_id, **more):
    return p.ok("POST", "/projects", brand_id=brand_id, name="Launch", **more)["id"]


def uploaded(p, data=b"video", client_id=None):
    up = begin(p, len(data), client_id=client_id)
    send(p, up, [1], data)
    p.ok("POST", f"/uploads/{up['id']}/complete")
    return up["id"]


def work():
    """Do every waiting job."""
    n = 0
    while lease := jobs.claim("test"):
        assert run.main(str(lease.org_id), str(lease.job_id), str(lease.token)) == run.FINISHED
        n += 1
    return n


def stored(storage):
    s3, bucket = storage
    return {o["Key"] for o in s3.list_objects_v2(Bucket=bucket).get("Contents", [])}


def pixel(video, x, y, at=5):
    out = subprocess.run(["ffmpeg", "-v", "error", *(["-ss", str(at)] if at else []), "-i", str(video), "-frames:v", "1", "-vf",
                          f"crop=8:8:{x}:{y},scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return tuple(out)


def near(a, b):
    return all(abs(x - y) < 40 for x, y in zip(a, b, strict=True))


# ---------------------------------------------------------------- the acceptance test
def test_an_uploaded_video_becomes_clips_in_its_clients_brand(boss, storage, sample_video, tmp_path):
    other = client(boss, "Zen", rights_attested=True)
    red = brand(boss, kit={"colors": {"highlight": "#FF0000"}, "formats": ["vertical"], "watermark": "@acme"})
    blue = brand(boss, client_id=other, kit={"colors": {"highlight": "#0000FF"}, "formats": ["square"]})
    assert logo(boss, red["id"], png((0, 200, 0))).json()["kit_version"] == 2
    data, made = sample_video.read_bytes(), {}
    for b, c in ((red, boss.client), (blue, other)):
        src = boss.ok("POST", "/sources", project_id=project(boss, b["id"], options=FAST), title="Talk",
                      upload_id=uploaded(boss, data, c))
        assert (src["status"], src["title"], src["client_id"]) == ("pending", "Talk", c)
        made[c] = src["id"]
    assert work() == 4  # each video, and one clip of each

    for c, shape, bar, corner in ((boss.client, (1080, 1920), (255, 0, 0), (0, 200, 0)),
                                  (other, (1080, 1080), (0, 0, 255), None)):
        src = boss.get(f"/sources/{made[c]}")
        assert src["status"] == "ready" and 89 < src["duration_s"] < 91 and src["progress"][-1]["state"] == "done"
        [clip] = boss.get(f"/clips?client_id={c}")["items"]
        assert (clip["render_status"], clip["version"], clip["review_status"]) == ("ready", 1, "draft")
        [version] = boss.get(f"/clips/{clip['id']}/versions")["items"]
        assert (version["width"], version["height"]) == shape and version["copy"]["title"] == clip["title"]
        media = boss.get(f"/clips/{clip['id']}/media")
        assert httpx.get(media["cover_url"]).content[:2] == b"\xff\xd8"
        video = tmp_path / f"{c}.mp4"
        video.write_bytes(httpx.get(media["video_url"]).content)
        assert near(pixel(video, 10, shape[1] - 12, at=8), bar)  # the progress bar
        seen = pixel(video, 100, int(shape[1] * 0.04) + 40)
        assert near(seen, corner) if corner else not near(seen, (0, 200, 0))
    assert boss.get("/clips?limit=1")["next_cursor"]


def test_editing_a_clip(boss, storage, sample_video):
    b = brand(boss, kit={"formats": ["square"]})
    boss.ok("POST", "/sources", project_id=project(boss, b["id"], options=FAST),
            upload_id=uploaded(boss, sample_video.read_bytes()))
    work()
    [c] = boss.get("/clips")["items"]
    path = f"/clips/{c['id']}"

    # Texts are ready at once, and keep the video
    done = boss.ok("POST", f"{path}/versions", base_version=1, title="A better title", caption="Hello there")
    assert (done["version"], done["render_status"], done["title"]) == (2, "ready", "A better title")
    v2, v1 = boss.get(f"{path}/versions")["items"]
    assert "Hello there" in v2["copy"]["instagram"] and v2["copy"]["title"] == "A better title" != v1["copy"]["title"]
    assert v1["content_hash"] != v2["content_hash"]
    assert work() == 0

    # Two people edit the same version: the second one is told
    assert code(boss("POST", f"{path}/versions", base_version=1, title="Mine")) == (409, "version_changed")
    assert code(boss("POST", f"{path}/versions", base_version=2)) == (422, "invalid")
    assert code(boss("POST", f"{path}/versions", base_version=2, start_s=0, end_s=2)) == (422, "invalid")
    assert code(boss("POST", f"{path}/versions", base_version=2, start_s=80, end_s=95)) == (422, "invalid")

    # Everything else renders again. The earlier versions stay
    boss.ok("POST", f"{path}/versions", base_version=2, start_s=40, end_s=52, hook="Watch this", progress_bar=False)
    assert code(boss("POST", f"{path}/versions", base_version=2, title="x")) == (409, "wrong_state")
    assert boss.get(f"{path}/media")["video_url"]  # the finished version can still be watched
    assert work() == 1
    now = boss.get(path)
    assert (now["version"], now["title"], now["render_status"]) == (3, "A better title", "ready")
    v3, *_ = boss.get(f"{path}/versions")["items"]
    assert abs(v3["duration_s"] - 12) < 0.5 and v3["edit_spec"]["hook_text"] == "Watch this"
    assert "Hello there" in v3["copy"]["instagram"]
    assert "attachment" in boss.get(f"{path}/media?version=1&download=true")["video_url"]
    assert code(boss("GET", f"{path}/media?version=9")) == (404, "not_found")

    # Deleting removes the files too. Two versions share one video
    assert len(stored(storage)) == 7  # the video, two renders with covers, and the editor's piece with its pictures
    boss.ok("DELETE", path)
    jobs.remove_unused_files()
    assert len(stored(storage)) == 1 and boss.get("/clips")["items"] == []
    boss.ok("DELETE", f"/sources/{now['source_id']}")
    jobs.remove_unused_files()
    assert stored(storage) == set()


# ---------------------------------------------------------------- brands
def test_brand_kits(boss, hire):
    b = brand(boss, voice={"tone": "warm", "avoid": ["cheap"]})
    assert code(boss("POST", f"/clients/{boss.client}/brands", name="Main")) == (409, "name_taken")
    kit = {"colors": {"keyword": "#00ff00"}, "caption_style": "minimal"}
    new = boss.ok("PATCH", f"/brands/{b['id']}", base_version=1, kit=kit)
    assert (new["kit_version"], new["kit"]["caption_style"], new["voice"]["tone"]) == (2, "minimal", "warm")
    assert code(boss("PATCH", f"/brands/{b['id']}", base_version=1, name="Late")) == (409, "version_changed")
    for bad in ({"colors": {"keyword": "red"}}, {"formats": ["round"]}, {"font": "Comic Sans"}):
        assert code(boss("PATCH", f"/brands/{b['id']}", base_version=2, kit=bad)) == (422, "invalid")
    ed = hire(boss, "ed", "editor", [boss.client])
    assert ed.get(f"/brands/{b['id']}")["name"] == "Main"
    assert code(ed("PATCH", f"/brands/{b['id']}", base_version=2, name="x")) == (403, "forbidden")
    viewer = hire(boss, "vic", "viewer", [boss.client])
    for path in (f"/brands/{b['id']}", "/projects", "/sources", "/clips"):
        assert code(viewer("GET", path)) == (403, "forbidden")


def test_logos(boss, storage):
    b = brand(boss)["id"]
    assert code(logo(boss, b, b"GIF89a" + b"x" * 50)) == (415, "unsupported_type")
    assert code(logo(boss, b, png((1, 2, 3), w=8))) == (422, "invalid")
    assert code(logo(boss, b, png((1, 2, 3)) + b"x" * 2 * storage_mb())) == (413, "too_large")
    assert code(logo(boss, b, b"x" * 4 * storage_mb())) == (413, "too_large")
    first = httpx.get(logo(boss, b, png((1, 2, 3))).json()["logo_url"]).content
    assert first == png((1, 2, 3))
    logo(boss, b, png((4, 5, 6)))
    assert len(stored(storage)) == 2
    jobs.remove_unused_files()
    assert len(stored(storage)) == 1
    assert boss.ok("DELETE", f"/brands/{b}/logo")["logo_url"] is None


def storage_mb():
    return 1024 * 1024


# ---------------------------------------------------------------- sources
def test_sources_need_the_clients_consent_and_their_own_file(boss):
    p = project(boss, brand(boss)["id"])
    bare = client(boss, "Bare")
    bare_project = project(boss, brand(boss, client_id=bare)["id"])
    assert code(boss("POST", "/sources", project_id=bare_project, upload_id=uploaded(boss, client_id=bare))
                ) == (409, "rights_missing")
    up = uploaded(boss)
    boss.ok("PATCH", f"/clients/{bare}", rights_attested=True)
    assert code(boss("POST", "/sources", project_id=bare_project, upload_id=up)) == (409, "wrong_state")
    open_one = begin(boss, 5)["id"]
    assert code(boss("POST", "/sources", project_id=p, upload_id=open_one)) == (409, "wrong_state")
    s = boss.ok("POST", "/sources", project_id=p, upload_id=up)
    assert (s["title"], s["file_name"]) == ("Talk", "Talk.MP4")
    assert code(boss("POST", "/sources", project_id=p, upload_id=up)) == (409, "wrong_state")  # a double click
    assert len(boss.get("/jobs")["items"]) == 1
    assert code(boss("DELETE", f"/uploads/{up}")) == (409, "wrong_state")
    jobs.claim("busy")
    assert code(boss("DELETE", f"/sources/{s['id']}")) == (409, "wrong_state")


def test_projects(boss, hire):
    b = brand(boss)["id"]
    ed = hire(boss, "ed", "editor", [boss.client])
    p = project(ed, b, owner_id=ed.member, due_at="2027-01-05T10:00:00Z", options={"clips": 2})
    got = boss.get(f"/projects/{p}")
    assert (got["stage"], got["owner"]["id"], got["options"]["clips"]) == ("production", ed.member, 2)
    got = ed.ok("PATCH", f"/projects/{p}", due_at=None, stage="archived")
    assert (got["due_at"], got["stage"], got["owner"]["id"]) == (None, "archived", ed.member)
    assert code(ed("PATCH", f"/projects/{p}", stage="published")) == (422, "invalid")
    assert code(ed("PATCH", f"/projects/{p}", owner_id=str(uuid.uuid4()))) == (404, "not_found")
    ids = {p, project(boss, b), project(boss, b)}
    first = boss.get("/projects?limit=2")
    rest = boss.get(f"/projects?limit=2&cursor={first['next_cursor']}")
    assert {x["id"] for x in first["items"] + rest["items"]} == ids and rest["next_cursor"] is None
    assert code(boss("GET", "/projects?cursor=nonsense")) == (422, "invalid")


# ---------------------------------------------------------------- clean-up
def test_old_and_unused_files_are_removed(boss, storage, db):
    p = project(boss, brand(boss)["id"])
    old = boss.ok("POST", "/sources", project_id=p, upload_id=uploaded(boss))["id"]
    new = boss.ok("POST", "/sources", project_id=p, upload_id=uploaded(boss))["id"]
    uploaded(boss)  # never used
    sql(db, "UPDATE source_videos SET created_at = now() - interval '91 days' WHERE id = :i", i=old)
    sql(db, "UPDATE uploads SET expires_at = now() - interval '1 minute' WHERE status = 'complete'")
    assert content.expire_sources() == 0  # its job is still waiting
    sql(db, "UPDATE processing_jobs SET status = 'succeeded' WHERE subject_id = :i", i=old)
    assert (content.expire_sources(), uploads.remove_expired(), jobs.remove_unused_files()) == (1, 1, 2)
    assert [boss.get(f"/sources/{x}")["status"] for x in (old, new)] == ["expired", "pending"]
    assert len(stored(storage)) == 1
    sql(db, "DELETE FROM clients WHERE id = :i", i=boss.client)  # everything of a client
    jobs.remove_unused_files()
    assert stored(storage) == set()


# ---------------------------------------------------------------- AI
def test_the_worker_gets_the_chosen_model_and_the_brands_voice(boss, monkeypatch):
    monkeypatch.setattr(ai.llm, "list_models", lambda *a, **k: ["claude-sonnet-5-6"])
    choice, rest = {"provider": "claude", "model": "claude-sonnet-5-6"}, {"fallback": None, "monthly_tokens": None}
    assert code(boss("PUT", "/ai/choice", **choice)) == (409, "wrong_state")  # no key yet
    boss.ok("PUT", "/ai/providers/claude/key", key="sk-secret-1234")
    assert code(boss("PUT", "/ai/choice", provider="claude", model="other")) == (422, "invalid")
    assert boss.ok("PUT", "/ai/choice", **choice) == choice | rest == boss.get("/ai/choice")

    from app.modules.all_models import Brand
    from app.services import llm
    from app.utils import runtime_settings
    with tenant_session(boss.org_uuid) as s:
        prefs = ai.preferences(s) | run.brands.preferences(Brand(kit={}, voice={"tone": "calm", "avoid": ["cheap"]}))
    cfg = runtime_settings.DEFAULTS | prefs
    assert llm.enabled(cfg) and runtime_settings.api_key(cfg) == "sk-secret-1234"
    asked = []
    monkeypatch.setattr(llm, "chat_json", lambda system, user, *a, **k: asked.append(user) or {})
    llm.clip_metadata("words", "Talk", "vertical", cfg)
    assert "Tone: calm" in asked[0] and "Never use these words: cheap" in asked[0]
    boss.ok("DELETE", "/ai/providers/claude/key")
    assert boss.get("/ai/choice") == {"provider": None, "model": None} | rest


def test_a_brands_preview_is_a_real_render(boss, hire, storage, tmp_path):
    b = brand(boss, kit={"formats": ["square"], "colors": {"highlight": "#FF0000", "hook_background": "#0000FF"}})
    path = f"/brands/{b['id']}"
    assert b["preview"] == {"status": "none", "url": None}
    logo(boss, b["id"], png((0, 200, 0)))
    for _ in range(2):  # asking twice is one job
        assert boss.ok("POST", f"{path}/preview")["preview"]["status"] == "working"
    assert boss.get("/jobs")["items"] == []  # people see their videos there
    assert work() == 1
    shown = boss.get(path)["preview"]
    assert shown["status"] == "ready"
    picture = tmp_path / "preview.jpg"
    picture.write_bytes(httpx.get(shown["url"]).content)
    assert near(pixel(picture, 10, 1080 - 12, at=0), (255, 0, 0))  # progress bar
    assert near(pixel(picture, 100, int(1080 * 0.04) + 40, at=0), (0, 200, 0))  # logo
    blue = subprocess.run(["ffmpeg", "-v", "error", "-i", str(picture), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          capture_output=True, check=True).stdout
    hook = [i // 3 // 1080 for i in range(0, len(blue), 300) if near(blue[i:i + 3], (0, 0, 255))]
    assert len(hook) > 100 and min(hook) > int(1080 * 0.04) + 108  # the box of the hook, below the logo

    # A change makes it old, the next one replaces it, and the file of the old one goes
    before = stored(storage)
    changed = boss.ok("PATCH", path, base_version=2, kit={"caption_style": "minimal"})
    assert changed["preview"]["status"] == "none" and changed["preview"]["url"]
    boss.ok("POST", f"{path}/preview")
    assert work() == 1
    jobs.remove_unused_files()
    assert len(stored(storage)) == len(before)
    assert boss.ok("POST", f"{path}/preview")["preview"]["status"] == "ready" and work() == 0
    assert hire(boss, "eva", "editor")("POST", f"{path}/preview").status_code == 404  # not their client


def test_a_preview_that_failed_can_be_asked_for_again(boss, monkeypatch):
    b = brand(boss)
    path = f"/brands/{b['id']}"
    boss.ok("POST", f"{path}/preview")
    lease = jobs.claim("test")
    jobs.fail(lease, "failed", "No luck.")
    assert boss.get(path)["preview"]["status"] == "failed"
    assert boss.ok("POST", f"{path}/preview")["preview"]["status"] == "working"
    assert work() == 1 and boss.get(path)["preview"]["status"] == "ready"


def test_lists_say_what_is_in_them(boss, storage, sample_video):
    b = brand(boss, kit={"formats": ["square"]})
    p = project(boss, b["id"], options=FAST)
    src = boss.ok("POST", "/sources", project_id=p, title="Talk 100%", upload_id=uploaded(boss, sample_video.read_bytes()))
    assert src["job"]["status"] == "queued"
    counts = lambda: [boss.get("/projects")["items"][0][k] for k in ("videos", "clips", "clips_ready")]  # noqa: E731
    assert counts() == [1, 0, 0]
    assert work() == 2 and counts() == [1, 1, 1]
    [c] = boss.get("/clips")["items"]
    assert c["job"]["status"] == "succeeded" and c["duration_s"] > 10
    assert httpx.get(c["cover_url"]).content[:2] == b"\xff\xd8"
    found = lambda where, q: len(boss.get(f"/{where}?q={q}")["items"])  # noqa: E731
    assert [found("sources", q) for q in ("talk", "100%25", "%25%25", "_")] == [1, 1, 0, 0]
    assert found("clips", c["title"][:4]) == 1 and found("projects", "laun") == 1 and found("projects", "zzz") == 0


def test_every_number_of_the_dashboard_is_the_length_of_a_list(boss, storage, sample_video, hire):
    other = client(boss, "Zen", rights_attested=True)
    mine, theirs = (project(boss, brand(boss, client_id=c)["id"], options=FAST, due_at=due) for c, due in (
        (boss.client, "2030-01-02T10:00:00Z"), (other, "2030-01-01T10:00:00Z")))
    boss.ok("POST", "/sources", project_id=mine, upload_id=uploaded(boss, sample_video.read_bytes()), title="Talk")
    boss.ok("POST", "/sources", project_id=theirs, upload_id=uploaded(boss, b"no video", other), title="Broken")
    names = {j["title"]: j for j in boss.get("/jobs")["items"]}
    assert set(names) == {"Talk", "Broken"} and names["Talk"]["project_id"] == mine
    work()

    editor = hire(boss, "ed", "editor", [boss.client])
    for who, videos, failed in ((boss, 2, 1), (editor, 1, 0)):
        now = who.get("/dashboard")
        assert (now["videos"], now["videos_failed"], now["clips_ready"], now["clips_failed"]) == (videos, failed, 1, 0)
        size = lambda path: len(who.get(path)["items"])  # noqa: B023, E731
        assert now["clients"] == size("/clients") == videos
        assert now["videos"] == size("/sources") and now["videos_failed"] == size("/sources?status=failed")
        assert now["clips_ready"] == size("/clips?render_status=ready")
        assert {s["stage"]: s["projects"] for s in now["stages"]}["production"] == size("/projects?stage=production")
        assert len(now["clips_by_day"]) == 14 and [d["clips"] for d in now["clips_by_day"]] == [0] * 13 + [1]
        assert size(f"/clips?made_on={now['clips_by_day'][-1]['day']}") == 1
        assert size(f"/clips?made_on={now['clips_by_day'][-2]['day']}") == 0
        assert [p["id"] for p in now["due"]] == [theirs, mine][-videos:]
        assert [c["project_id"] for c in now["recent_clips"]] == [mine]


def test_the_dashboard_counts_days_in_the_workspaces_time_zone(boss, storage, sample_video):
    from sqlalchemy import text

    from app.core.tenancy import tenant_session
    boss.ok("POST", "/sources", project_id=project(boss, brand(boss)["id"], options=FAST),
            upload_id=uploaded(boss, sample_video.read_bytes()))
    work()
    boss.ok("PATCH", "", timezone="Asia/Kolkata")
    days = boss.get("/dashboard")["clips_by_day"]
    with tenant_session(boss.org_uuid) as s:  # half past midnight in India is still the day before in UTC
        s.execute(text("UPDATE clips SET created_at = (CAST(:d AS date) + time '00:30') AT TIME ZONE 'Asia/Kolkata'"),
                  {"d": days[-3]["day"]})
    assert [d["clips"] for d in boss.get("/dashboard")["clips_by_day"]][-3:] == [1, 0, 0]
