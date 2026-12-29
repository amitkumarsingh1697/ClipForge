"""N-1 and N-2: numbers are collected on a schedule, kept with their history, and shown without inventing any."""
import pytest
from pg import database, db  # noqa: F401
from test_posts import ready  # noqa: F401
from test_reports import ALL, make, page, posted  # noqa: F401
from test_review import crew, more_clips, stage  # noqa: F401
from test_social import double, double_url, world  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, mails, outbox, s3_server, sql, storage  # noqa: F401

from app.modules.analytics import collect
from app.modules.reports import service as reports


def due(db):  # noqa: F811
    sql(db, "UPDATE post_numbers SET next_at = now()")


def ask(db):  # noqa: F811
    due(db)
    return collect.ask_due()


def results(boss, **more):
    return boss.get(f"/analytics/clients/{boss.client}?" + "&".join(f"{k}={v}" for k, v in more.items()))


def by(rows):
    return {x["platform"]: x for x in rows}


def rows(db, what="*", where="true"):  # noqa: F811
    return sql(db, f"SELECT {what} FROM post_numbers WHERE {where}")


def test_a_published_post_is_asked_about_on_its_own(posted, world, db):  # noqa: F811
    assert rows(db, "count(*), min(next_at) > now()") == [(4, True)]  # no platform has numbers right away
    assert collect.ask_due() == 0
    assert ask(db) == 4
    p = by(results(posted)["platforms"])
    assert p["youtube"]["views"] == {"value": 1200, "known": 1} and p["instagram"]["avg_watch_s"] == {"value": 7.5, "known": 1}
    assert p["youtube"]["likes"] == {"value": None, "known": 0} and p["youtube"]["comments"] == {"value": 0, "known": 1}  # hidden is not zero
    assert collect.ask_due() == 0  # not before its time


def test_no_number_adds_up_platforms_and_youtube_has_no_calculated_ones(posted, db):  # noqa: F811
    ask(db)
    r = results(posted)
    assert set(r) == {"first_day", "timezone", "as_of", "platforms", "posts", "posts_total"} and r["posts_total"] == 4
    p = by(r["platforms"])
    assert p["youtube"]["engagement"] is None
    assert p["instagram"]["engagement"] == {"value": pytest.approx(35 / 3), "known": 1}
    assert page(posted, make(posted))["totals"] is None


@pytest.mark.parametrize("age, wait", [("1 hour", 6), ("5 days", 24), ("30 days", 24 * 7), ("200 days", 24 * 14), ("800 days", None)])
def test_older_posts_are_asked_about_less_often(posted, db, age, wait):  # noqa: F811
    sql(db, f"UPDATE posts SET published_at = now() - interval '{age}'")
    ask(db)
    for platform, hours in rows(db, "(SELECT platform FROM social_accounts WHERE id = social_account_id), "
                                    "extract(epoch FROM next_at - now()) / 3600"):
        # YouTube wants to hear again that the video still exists, for as long as its numbers are kept
        expected = 24 * 14 if wait is None and platform == "youtube" else wait
        assert hours is None if expected is None else float(hours) == pytest.approx(expected, abs=0.1), platform


def test_history_is_kept_and_a_gap_does_not_erase_what_was_known(posted, world, db):  # noqa: F811
    ask(db)
    sql(db, "UPDATE analytics_snapshots SET captured_at = captured_at - interval '2 days'")
    youtube = next(p["id"] for p in world.posts if p["platform"] == "youtube")
    world.numbers[youtube]["viewCount"] = "5000"
    ask(db)
    r = results(posted)
    assert [d["views"] for d in by(r["platforms"])["youtube"]["views_by_day"]] == [1200, 1200, 5000]
    post = by(r["posts"])["youtube"]
    world.posts = [p for p in world.posts if p["platform"] != "youtube"]
    ask(db)
    one = posted.get(f"/analytics/posts/{post['id']}")
    assert one["views"] == 5000 and "can't be seen" in one["missing"] and one["captured_at"] == post["captured_at"]
    assert [h["views"] for h in one["history"]] == [1200, 5000]


def test_a_platform_that_is_down_is_asked_again_in_an_hour(posted, world, db):  # noqa: F811
    world.down.add("graph.facebook.com")
    ask(db)
    p = by(results(posted)["posts"])
    assert p["instagram"]["views"] is None and p["instagram"]["missing"] is None and p["youtube"]["views"] == 1200
    assert rows(db, "count(*)", "asked_at IS NULL AND next_at BETWEEN now() + interval '55 minutes' AND now() + interval '1 hour'") == [(2,)]
    world.down.clear()
    ask(db)
    assert by(results(posted)["posts"])["instagram"]["views"] == 300


def test_a_lost_account_says_so_and_a_deleted_post_is_forgotten(posted, db):  # noqa: F811
    sql(db, "UPDATE social_accounts SET status = 'needs_reconnect' WHERE platform = 'tiktok'")
    ask(db)
    assert "not connected" in by(results(posted)["posts"])["tiktok"]["missing"]
    sql(db, "DELETE FROM posts")
    assert rows(db, "count(*)") == [(0,)] and sql(db, "SELECT count(*) FROM analytics_snapshots") == [(0,)]


def test_a_crash_does_not_lose_a_post(posted, db, monkeypatch):  # noqa: F811
    real = collect.numbers.read
    monkeypatch.setattr(collect.numbers, "read", lambda *a: 1 / 0)
    assert ask(db) == 0
    assert collect.ask_due() == 0 and rows(db, "count(*)", "next_at < now() + interval '11 minutes'") == [(4,)]
    monkeypatch.setattr(collect.numbers, "read", real)
    assert ask(db) == 4


def test_tiktoks_number_of_the_video_is_remembered(posted, world, db):  # noqa: F811
    sql(db, "UPDATE posts SET external_id = NULL WHERE social_account_id IN (SELECT id FROM social_accounts WHERE platform = 'tiktok')")
    ask(db)
    assert by(results(posted)["posts"])["tiktok"]["views"] == 10
    assert sql(db, "SELECT count(*) FROM posts WHERE external_id IS NULL") == [(0,)]


def test_a_post_nobody_knows_the_number_of_is_not_asked_about(posted, db):  # noqa: F811
    sql(db, "UPDATE posts SET external_id = NULL, progress = '{}'")
    ask(db)
    assert "did not say which video" in by(results(posted)["posts"])["youtube"]["missing"]
    assert rows(db, "count(*)", "next_at IS NULL") == [(3,)]


def test_youtubes_watch_time_when_the_channel_allows_it(posted, world, db):  # noqa: F811
    youtube = next(p for p in world.posts if p["platform"] == "youtube")
    world.numbers[youtube["id"]] |= {"views": 1100, "shares": 0, "averageViewDuration": 21, "averageViewPercentage": 71.4}
    ask(db)
    p = by(results(posted)["posts"])["youtube"]
    assert (p["views"], p["shares"], p["avg_watch_s"], p["avg_view_pct"]) == (1200, 0, 21, 71.4)
    world.scopes[youtube["login"]] = "https://www.googleapis.com/auth/youtube.readonly"
    ask(db)
    p = by(results(posted)["posts"])["youtube"]
    assert (p["views"], p["shares"], p["avg_watch_s"], p["missing"]) == (1200, None, None, None)


def test_youtube_numbers_that_could_not_be_confirmed_are_deleted(posted, db):  # noqa: F811
    ask(db)
    sql(db, "UPDATE post_numbers SET captured_at = now() - interval '31 days'")
    collect.forget_unconfirmed()
    p = by(results(posted)["posts"])
    assert p["youtube"]["views"] is None and "deleted" in p["youtube"]["missing"] and p["instagram"]["views"] == 300
    assert sql(db, "SELECT count(*) FROM analytics_snapshots") == [(3,)]
    ask(db)
    assert by(results(posted)["posts"])["youtube"]["views"] == 1200


def test_a_report_fills_the_history_too(posted, db):  # noqa: F811
    make(posted)
    assert sql(db, "SELECT count(*) FROM analytics_snapshots") == [(4,)]
    assert by(results(posted)["posts"])["youtube"]["views"] == 1200


def test_what_the_clip_was_like_stays_with_the_post(posted, db):  # noqa: F811
    ask(db)
    posted.ok("DELETE", f"/clips/{posted.ids['clip_id']}")
    traits = sql(db, "SELECT DISTINCT traits FROM posts")
    assert len(traits) == 1 and traits[0][0]["seconds"] == 30
    g = by(results(posted)["platforms"])["instagram"]["groups"]
    assert g["length"] == [{"name": "20 to 35 s", "posts": 1, "views": {"value": 300, "known": 1}, "average": 300}]


def test_only_the_campaign_and_days_that_were_asked_for(posted, db):  # noqa: F811
    ask(db)
    c = posted.ok("POST", "/campaigns", brand_id=posted.ids["brand_id"], name="Launch")["id"]
    assert results(posted, campaign_id=c)["posts"] == []
    sql(db, "UPDATE content_projects SET campaign_id = :c", c=c)
    r = results(posted, campaign_id=c)
    assert r["posts_total"] == 4 and r["posts"][0]["campaign"] == "Launch"
    sql(db, "UPDATE posts SET published_at = now() - interval '20 days'")
    assert results(posted, days=10)["posts"] == [] and results(posted, days=30)["posts_total"] == 4
    other = client(posted, "Other")
    assert code(posted("GET", f"/analytics/clients/{other}?campaign_id={c}")) == (404, "not_found")
    assert code(posted("GET", f"/analytics/clients/{other}?days=400")) == (422, "invalid")


def test_people_see_only_their_clients(posted, db, hire, agency):  # noqa: F811
    ask(db)
    other = client(posted, "Other")
    post = results(posted)["posts"][0]["id"]
    mine, theirs = hire(posted, "vera", "viewer", [posted.client]), hire(posted, "otto", "viewer", [other])
    assert mine.get(f"/analytics/clients/{posted.client}")["posts_total"] == 4 and mine.get(f"/analytics/posts/{post}")["id"] == post
    assert code(theirs("GET", f"/analytics/clients/{posted.client}")) == (404, "not_found")
    assert code(theirs("GET", f"/analytics/posts/{post}")) == (404, "not_found")
    nosy = agency("rival")
    assert code(nosy("GET", f"/analytics/posts/{post}")) == (404, "not_found")
    assert nosy.get("/analytics/overview")["published"] == 0


def test_the_agencys_overview_counts_work_not_views(posted, db, hire):  # noqa: F811
    other = client(posted, "Aardvark")
    o = posted.get("/analytics/overview")
    assert (o["clients"], o["published"], o["failed"], o["scheduled"]) == (2, 4, 0, 0) and "views" not in str(o)
    assert [c["name"] for c in o["by_client"]][0] == "Aardvark" and o["by_client"][1]["published"] == 4
    assert {p["platform"]: p["published"] for p in o["platforms"]} == dict.fromkeys(ALL, 1)
    sql(db, "UPDATE posts SET status = 'failed' WHERE id = (SELECT id FROM posts LIMIT 1)")
    o = posted.get("/analytics/overview?days=1")
    assert (o["published"], o["failed"]) == (3, 1)
    boss = hire(posted, "mona", "account_manager", [other])
    assert boss.get("/analytics/overview")["published"] == 0  # another colleague's client
    assert code(hire(posted, "vera", "viewer", [posted.client])("GET", "/analytics/overview")) == (403, "forbidden")


def test_reports_and_the_regular_round_can_overlap(posted, db):  # noqa: F811
    due(db)
    make(posted, fill=False)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(3) as pool:
        for f in [pool.submit(collect.ask_due), pool.submit(collect.ask_due), pool.submit(reports.fill_due)]:
            f.result()
    assert rows(db, "count(*)", "captured_at IS NOT NULL") == [(4,)]
