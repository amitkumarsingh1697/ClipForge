"""W-7: nothing unapproved is posted, and nothing is posted twice, whatever breaks on the way."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pg import database, db  # noqa: F401
from test_notifications import told
from test_review import crew, more_clips, stage  # noqa: F401
from test_social import accounts, connect, double_url, world  # noqa: F401
from test_workspaces import agency, hire, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app.core import storage as files
from app.core.tenancy import tenant_session
from app.modules.content.models import Clip, ClipVersion
from app.modules.posts import publishers, service
from app.modules.review import state

VIDEO = bytes(range(256)) * 4 * 9000  # 9.2 MB: more than one piece for YouTube
COPY = {"title": "Big win", "youtube_description": "How it went", "youtube_tags": ["win"], "youtube_category": "24",
        "instagram": "Big win #win", "tiktok": "Big win #win", "facebook": "Big win #win"}
SEEN = {"visibility": "public"}
TT = {"visibility": "PUBLIC_TO_EVERYONE", "comments": True}
ALL = "youtube", "instagram", "facebook", "tiktok"


def approve(boss, clip_id, **version):
    with tenant_session(boss.org_uuid) as s:
        clip = s.get(Clip, uuid.UUID(clip_id))
        old = s.get(ClipVersion, clip.current_version_id)
        new = ClipVersion(id=uuid.uuid4(), clip_id=clip.id, version=old.version + 1, edit_spec=old.edit_spec, content_hash=b"y",
                          **{"copy": COPY, "video_key": "org/clip.mp4", "video_sha256": b"x", "cover_key": "org/cover.jpg",
                             "bytes": len(VIDEO), "duration_s": 30, "width": 1080, "height": 1920, **version})
        s.add(new)
        s.flush()
        clip.current_version_id = new.id
        state.set_clip(s, clip, "approved")
    return new.version


@pytest.fixture
def ready(crew, world, storage, monkeypatch):  # noqa: F811
    boss, ed, rita = crew
    files.put_bytes("org/clip.mp4", VIDEO, "video/mp4")
    files.put_bytes("org/cover.jpg", b"jpeg", "image/jpeg")
    boss.version = approve(boss, boss.ids["clip_id"])
    for provider in ("google", "meta", "tiktok"):
        connect(boss, boss.client, provider, "acme")
    boss.accounts = {k: a["id"] for k, a in accounts(boss, boss.client).items()}
    monkeypatch.setattr(service, "RETRY", (0,))
    wait = publishers.Wait.__init__
    monkeypatch.setattr(publishers.Wait, "__init__", lambda self, seconds=0: wait(self, 0))
    return boss


def to(boss, *names, **more):
    return [{"account_id": boss.accounts[n], **(SEEN if n == "youtube" else TT if n == "tiktok" else {}), **more} for n in names]


def plan(boss, *names, at=None, version=None, clip=None):
    return boss.ok("POST", "/posts", clip_id=clip or boss.ids["clip_id"], version=version or boss.version, publish_at=at,
                   accounts=to(boss, *names))["items"]


def posts(boss, **q):
    return {p["platform"]: p for p in boss.get("/posts?" + "&".join(f"{k}={v}" for k, v in q.items()))["items"]}


def later(hours=24):
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


def run(rounds=8):
    for _ in range(rounds):
        service.publish_due()


def test_a_clip_is_posted_everywhere_with_the_approved_words(ready, world):
    boss = ready
    plan(boss, *ALL)
    assert stage(boss) == "scheduled"
    run()
    found = posts(boss)
    assert {k: p["status"] for k, p in found.items()} == dict.fromkeys(ALL, "published"), found
    out = {p["platform"]: p for p in world.posts}
    assert len(world.posts) == 4 and {p["bytes"] for p in world.posts} == {len(VIDEO)}
    assert (out["youtube"]["title"], out["youtube"]["description"], out["youtube"]["tags"]) == ("Big win", "How it went", ["win"])
    assert out["instagram"]["title"] == out["tiktok"]["title"] == out["facebook"]["title"] == "Big win #win"
    assert found["youtube"]["link"].endswith(out["youtube"]["id"]) and found["youtube"]["visibility"] == "public"
    assert all(p["link"].startswith("https://www.") for p in found.values()), found
    assert world.calls["youtube.thumbnail"] == 1
    assert stage(boss) == "published"
    # Its planner did it, so the planner is the one who hears of it
    assert sum("is on" in str(t) for t in told(boss)) == 4
    # It is there, so it can't be planned there again
    r = boss("POST", "/posts", clip_id=boss.ids["clip_id"], version=boss.version, publish_at=None, accounts=to(boss, "youtube"))
    assert code(r) == (422, "invalid") and "already" in r.json()["error"]["message"]
    # Reports still need it when the clip is gone
    boss.ok("DELETE", f"/clips/{boss.ids['clip_id']}")
    assert {p["clip_id"] for p in posts(boss).values()} == {None} and len(posts(boss)) == 4


class Killed(BaseException):
    """The process is gone: no handler of ours runs."""


@pytest.mark.parametrize("platform", ALL)
@pytest.mark.parametrize("how", ["the process dies", "the answer is lost"])
def test_no_crash_posts_twice(ready, world, db, monkeypatch, platform, how):  # noqa: F811
    """Breaks after each single request to the platform in turn. The platform has always done what was asked."""
    boss, real = ready, publishers.send
    count = 0
    while True:
        break_at, asked = count + 1, 0

        def breaking(*a, at=break_at, **kw):
            nonlocal asked
            asked += 1
            r = real(*a, **kw)
            if asked == at:
                raise Killed if how == "the process dies" else publishers.Unavailable("Nobody knows.")
            return r

        monkeypatch.setattr(publishers, "send", breaking)
        clip = boss.ids["clip_id"]
        world.posts.clear()
        plan(boss, platform)
        for _ in range(12):
            try:
                service.publish_due()
            except Killed:
                pass
            sql(db, "UPDATE posts SET claimed_until = now() WHERE claimed_until IS NOT NULL")  # five minutes later
        got = posts(boss, clip_id=clip)[platform]
        assert (got["status"], len(world.posts)) == ("published", 1), (break_at, got, world.posts)
        assert world.posts[0]["bytes"] == len(VIDEO)
        if asked < break_at:  # nothing was broken this time: every request had its turn
            break
        sql(db, "DELETE FROM posts")
        count += 1
    assert count >= 3


def test_what_can_not_be_found_out_is_left_to_a_person(ready, world, db):  # noqa: F811
    boss = ready
    plan(boss, "youtube")
    world.lose_answer.add("youtube.publish")
    service.publish_due()
    assert posts(boss)["youtube"]["status"] == "publishing"
    world.sessions.clear()  # YouTube forgets the upload
    run()
    [p] = posts(boss).values()
    assert p["status"] == "needs_check" and len(world.posts) == 1
    assert any("Check whether" in str(t) for t in told(boss))
    for path in ("cancel", "retry"):
        assert code(boss("POST", f"/posts/{p['id']}/{path}", **({} if path == "cancel" else {"publish_at": None}))) == (409, "wrong_state")
    run()
    assert len(world.posts) == 1
    boss.ok("POST", f"/posts/{p['id']}/resolve", posted=True, link="https://youtu.be/x")
    assert posts(boss)["youtube"]["link"] == "https://youtu.be/x" and stage(boss) == "published"


def test_nothing_unapproved_is_posted(ready, world, db, monkeypatch):  # noqa: F811
    boss = ready
    clip = f"/clips/{boss.ids['clip_id']}"
    [other] = more_clips(boss, 1)
    r = boss("POST", "/posts", clip_id=other, version=1, publish_at=None, accounts=to(boss, "youtube"))
    assert code(r) == (409, "not_approved")
    assert code(boss("POST", "/posts", clip_id=boss.ids["clip_id"], version=1, accounts=to(boss, "youtube"))) == (409, "version_changed")
    # Changed between planning and posting
    plan(boss, "youtube", at=later())
    boss.ok("POST", f"{clip}/versions", base_version=boss.version, title="Changed")
    assert "not approved any more" in posts(boss)["youtube"]["problem"] and stage(boss) == "production"
    sql(db, "UPDATE posts SET publish_at = now()")
    run()
    [p] = posts(boss).values()
    assert p["status"] == "failed" and "not approved" in p["error"] and world.posts == []
    assert code(boss("POST", f"/posts/{p['id']}/retry", publish_at=None)) == (409, "not_approved")
    # Approved again, it goes out with the new version
    boss.version = approve(boss, boss.ids["clip_id"], copy=COPY | {"title": "Newer"})
    r = boss("POST", "/posts", clip_id=boss.ids["clip_id"], version=boss.version, publish_at=None, accounts=to(boss, "youtube"))
    assert "Open that post to try it again" in r.text
    boss.ok("POST", f"/posts/{p['id']}/retry", publish_at=None)
    # Taken back while the upload is under way: the last moment counts
    real = publishers.send

    def edited(method, url, *a, **kw):
        if "uploadType" in str(kw.get("params")):
            boss.ok("POST", f"{clip}/versions", base_version=boss.version, title="Changed again")
        return real(method, url, *a, **kw)

    monkeypatch.setattr(publishers, "send", edited)
    run()
    assert posts(boss)["youtube"]["status"] == "failed" and world.posts == []
    monkeypatch.setattr(publishers, "send", real)
    boss.version = approve(boss, boss.ids["clip_id"], copy=COPY | {"title": "Newest"})
    boss.ok("POST", f"/posts/{p['id']}/retry", publish_at=None)
    run()
    assert [x["title"] for x in world.posts] == ["Newest"]


def test_planning_moving_and_cancelling(ready, world, db, hire):  # noqa: F811
    boss = ready
    [p] = plan(boss, "youtube", at=later())
    run()
    assert world.posts == []
    boss.ok("PATCH", f"/posts/{p['id']}", publish_at=later(48))
    assert posts(boss, start=later(47).replace("+", "%2B"), end=later(49).replace("+", "%2B"))["youtube"]["status"] == "scheduled"
    assert posts(boss, start=later(23).replace("+", "%2B"), end=later(25).replace("+", "%2B")) == {}
    assert code(boss("PATCH", f"/posts/{p['id']}", publish_at=later(-1))) == (422, "invalid")
    assert boss.get("/clips?review_status=approved&unplanned=true")["items"] == []
    boss.ok("POST", f"/posts/{p['id']}/cancel")
    assert posts(boss) == {} and posts(boss, status="cancelled") and stage(boss) == "approved"
    assert len(boss.get("/clips?review_status=approved&unplanned=true")["items"]) == 1
    # A deleted clip takes its plans with it
    plan(boss, "youtube", at=later())
    boss.ok("DELETE", f"/clips/{boss.ids['clip_id']}")
    assert posts(boss) == {}
    ed = hire(boss, "eve", "editor", [boss.client])
    assert code(ed("POST", "/posts", clip_id=boss.ids["clip_id"], version=1, accounts=to(boss, "youtube"))) == (403, "forbidden")


def test_every_platform_has_its_rules(ready, world):
    boss = ready

    def refused(*names, version=None, **options):
        r = boss("POST", "/posts", clip_id=boss.ids["clip_id"], version=version or boss.version, publish_at=later(),
                 accounts=to(boss, *names, **options))
        assert code(r) == (422, "invalid") and posts(boss) == {}, r.text
        return r.json()["error"]["message"]
    assert "Choose who can see" in refused("tiktok", visibility=None)
    assert "Choose who can see" in refused("youtube", visibility="SELF_ONLY")
    assert "paid partnership" in refused("tiktok", visibility="SELF_ONLY", paid_partnership=True)
    boss.version = approve(boss, boss.ids["clip_id"], duration_s=120)
    assert "3 to 90" in refused("youtube", "facebook")  # all or nothing
    boss.version = approve(boss, boss.ids["clip_id"], copy=COPY | {"instagram": "#a " * 31, "title": "x" * 101})
    assert "30 hashtags" in refused("instagram")
    assert "100 characters" in refused("youtube")
    found = boss.get(f"/social-accounts/{boss.accounts['tiktok']}/posting")
    assert found["visibility"] == ["PUBLIC_TO_EVERYONE", "SELF_ONLY"] and found["comments"] and found["longest_s"] == 600


def test_failures_say_why_and_can_be_tried_again(ready, world, db):  # noqa: F811
    boss = ready
    world.refuse["youtube.start"] = 403, {"error": {"code": 403, "message": "No", "errors": [{"reason": "forbidden"}]}}
    [p] = plan(boss, "youtube")
    run()
    got = posts(boss)["youtube"]
    assert got["status"] == "failed" and "YouTube refused this: No" in got["error"] and stage(boss) == "scheduled"
    boss.ok("POST", f"/posts/{p['id']}/retry", publish_at=None)
    # Away for a moment: it goes on by itself
    world.down.add("www.googleapis.com")
    run(2)
    got = posts(boss)["youtube"]
    assert got["status"] == "publishing" and "not available" in got["error"]
    sql(db, "UPDATE posts SET started_at = started_at - interval '3 hours'")
    service.publish_due()
    assert posts(boss)["youtube"]["status"] == "failed"
    world.down.clear()
    boss.ok("POST", f"/posts/{p['id']}/retry", publish_at=None)
    # The permission is gone
    world.revoked.add("acme")
    run()
    assert posts(boss)["youtube"]["status"] == "failed" and accounts(boss, boss.client)["youtube"]["status"] == "needs_reconnect"
    assert code(boss("POST", f"/posts/{p['id']}/retry", publish_at=None)) == (409, "wrong_state")
    assert world.posts == []


def test_a_server_that_was_off_posts_nothing_by_surprise(ready, world, db):  # noqa: F811
    boss = ready
    plan(boss, "youtube", at=later())
    sql(db, "UPDATE posts SET publish_at = now() - interval '3 hours'")
    run()
    assert "not running" in posts(boss)["youtube"]["error"] and world.posts == []


def test_a_paused_client_gets_no_posts(ready, world, db):  # noqa: F811
    boss = ready
    plan(boss, "youtube", at=later())
    boss.ok("PATCH", f"/clients/{boss.client}", status="paused")
    sql(db, "UPDATE posts SET publish_at = now()")
    run()
    assert "paused" in posts(boss)["youtube"]["error"] and world.posts == []


def test_two_couriers_share_the_work(ready, world):
    from concurrent.futures import ThreadPoolExecutor

    boss = ready
    plan(boss, *ALL)
    with ThreadPoolExecutor(4) as pool:
        for _ in range(8):
            list(pool.map(lambda _: service.publish_due(), range(4)))
    assert sorted(p["platform"] for p in world.posts) == sorted(ALL)
    assert {p["status"] for p in posts(boss).values()} == {"published"}


def test_a_stopping_courier_does_not_start_the_last_step(ready, world):
    import threading

    boss = ready
    plan(boss, "youtube")
    stopping, real = threading.Event(), publishers.send

    def send(*a, **kw):
        stopping.set()
        return real(*a, **kw)
    publishers.send = send
    try:
        service.publish_due(stopping)
    finally:
        publishers.send = real
    assert world.posts == [] and posts(boss)["youtube"]["status"] == "publishing"
    run()
    assert len(world.posts) == 1
