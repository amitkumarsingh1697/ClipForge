"""O-6: campaigns that pay per view, and making a YouTube video public afterwards."""
import pytest
from pg import database, db  # noqa: F401
from test_posts import approve, ready  # noqa: F401
from test_reports import posted  # noqa: F401
from test_review import crew, more_clips, stage  # noqa: F401
from test_social import double_url, world  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app import pipeline
from app.config import get_settings
from app.modules.analytics import collect
from app.services import checks

PAY = {"marketplace": "whop", "page": "https://whop.com/x", "rate_minor": 200, "currency": "USD",
       "hashtags": ["streamerx", "ad"], "mentions": ["streamerx"]}


def campaign(boss, db, **more):  # noqa: F811
    made = boss.ok("POST", "/campaigns", brand_id=boss.ids["brand_id"], name="Streamer X", **({"pay": PAY} | more))
    sql(db, "UPDATE content_projects SET campaign_id = :c", c=made["id"])
    return made


# ---------------------------------------------------------------- the texts
def test_what_the_campaign_asks_for_is_in_every_text_and_never_cut():
    many = "#one #two #three #four #five #six @streamerx"
    p = pipeline.post_package("A very big win", {}, many)
    for k in ("youtube_description", "instagram", "tiktok", "facebook"):
        assert all(w in p[k] for w in many.split()), k


def test_a_clip_without_the_words_is_pointed_out(ready, db):  # noqa: F811
    path = f"/clips/{ready.ids['clip_id']}"
    assert "campaign" not in {c["kind"] for c in ready.get(f"{path}/checks")["items"]}
    campaign(ready, db)
    found = [c["text"] for c in ready.get(f"{path}/checks")["items"] if c["kind"] == "campaign"]
    assert len(found) == 1 and "“#streamerx”, “#ad”, “@streamerx”" in found[0] and "TikTok" in found[0]
    # Other texts for the same video bring the words along
    version = ready.get(path)["version"]
    ready.ok("POST", f"{path}/versions", base_version=version, title="Bigger win")
    assert "campaign" not in {c["kind"] for c in ready.get(f"{path}/checks")["items"]}


def test_a_word_inside_another_one_does_not_count():
    copy = dict.fromkeys(("youtube_description", "instagram", "tiktok", "facebook"), "Look #adventure")
    found = checks.find({"hook_text": "x"}, start=0, end=9, title="x", copy=copy, required="#ad")
    assert found[0]["kind"] == "campaign"


# ---------------------------------------------------------------- the money
def test_a_campaign_keeps_what_it_pays(ready, db):  # noqa: F811
    made = campaign(ready, db)
    assert made["pay"] == PAY | {"videos": None}
    path = f"/campaigns/{made['id']}"
    assert ready.ok("PATCH", path, base_version=1, name="Y")["pay"]["rate_minor"] == 200  # what is not sent stays
    for bad in ({"page": "javascript:alert(1)"}, {"hashtags": ["a b"]}, {"hashtags": ["<b>"]}, {"rate_minor": -1}, {"marketplace": "x"}):
        assert code(ready("PATCH", path, base_version=2, pay=PAY | bad)) == (422, "invalid"), bad
    assert ready.ok("PATCH", path, base_version=2, pay=None)["pay"] is None


def test_an_estimate_for_each_post_but_not_from_youtubes_numbers(posted, db, monkeypatch):  # noqa: F811
    c = campaign(posted, db)
    path = f"/analytics/campaigns/{c['id']}/earnings"
    r = posted.get(path)
    assert (r["posts_total"], r["estimated"], r["estimate_minor"]) == (4, 0, None)  # no numbers yet is not zero
    sql(db, "UPDATE post_numbers SET next_at = now()")
    collect.ask_due()
    r = posted.get(path)
    by = {p["platform"]: p for p in r["posts"]}
    assert {k: p["estimate_minor"] for k, p in by.items()} == {"youtube": None, "instagram": 60, "facebook": 10, "tiktok": 2}
    assert by["youtube"]["views"] == 1200 and by["youtube"]["link"].startswith("https://www.youtube.com/")
    assert (r["currency"], r["estimated"], r["estimate_minor"]) == ("USD", 3, 72)
    monkeypatch.setattr(get_settings(), "youtube_insights", True)
    assert posted.get(path)["estimate_minor"] == 312


def test_who_may_see_the_money(posted, hire, db):  # noqa: F811
    c = campaign(posted, db)
    other = client(posted, "Other")
    outsider = hire(posted, "olga", "content_manager", [other])
    assert code(outsider("GET", f"/analytics/campaigns/{c['id']}/earnings")) == (404, "not_found")


# ---------------------------------------------------------------- public on YouTube
@pytest.fixture
def private(posted, world, db):  # noqa: F811
    video = next(p for p in world.posts if p["platform"] == "youtube")
    video["visibility"] = "private"
    sql(db, "UPDATE posts SET visibility = 'private' WHERE external_id = :v", v=video["id"])
    posted.video = video
    posted.post = next(p for p in posted.get("/posts")["items"] if p["platform"] == "youtube")
    return posted


def test_a_private_video_becomes_public_and_keeps_its_other_settings(private, world):
    private.ok("POST", f"/posts/{private.post['id']}/public")
    assert private.video["visibility"] == "public"
    assert world.changed == [{"id": private.video["id"], "status": {"license": "youtube", "embeddable": False, "privacyStatus": "public"}}]
    assert next(p for p in private.get("/posts")["items"] if p["id"] == private.post["id"])["visibility"] == "public"
    private.ok("POST", f"/posts/{private.post['id']}/public")  # again: nothing to do
    assert len(world.changed) == 1


def test_only_what_is_still_approved_and_only_youtube(private, world, hire):
    path = f"/posts/{private.post['id']}/public"
    ed = hire(private, "eddy", "editor", [private.client])
    assert code(ed("POST", path)) == (403, "forbidden")
    tiktok = next(p for p in private.get("/posts")["items"] if p["platform"] == "tiktok")
    assert code(private("POST", f"/posts/{tiktok['id']}/public")) == (409, "wrong_state")
    approve(private, private.ids["clip_id"])  # another version than the one on YouTube
    assert code(private("POST", path)) == (409, "not_approved")
    assert world.changed == [] and private.video["visibility"] == "private"


def test_youtube_says_no(private, world):
    path = f"/posts/{private.post['id']}/public"
    private.video["locked"] = True
    r = private("POST", path)
    assert code(r) == (502, "platform_refused") and "YouTube Studio" in r.text
    # Connected before ClipForge asked for this permission: it still posts, so it stays connected
    world.scopes[private.video["login"]] = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
    r = private("POST", path)
    assert code(r) == (502, "platform_refused") and "Connect it again" in r.text
    assert {a["status"] for a in private.get("/social-accounts")["items"]} == {"connected"}
