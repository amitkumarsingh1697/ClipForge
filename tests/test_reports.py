"""W-9: a client's report has their look, only their posts, and only numbers that a platform gave."""
import csv
import io
import re
import uuid
import zlib
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pg import database, db  # noqa: F401
from test_content import png
from test_posts import plan, ready  # noqa: F401
from test_review import crew, more_clips, stage  # noqa: F401
from test_social import double, double_url, world  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import SITE, api, browser, code, mails, outbox, s3_server, sql, storage  # noqa: F401

from app.modules.posts import service as posts
from app.modules.reports import numbers, pdf, service
from app.modules.reports.models import Report

TODAY = datetime.now(ZoneInfo("Asia/Kolkata")).date()  # the test client's clock
ALL = "youtube", "instagram", "facebook", "tiktok"


@pytest.fixture
def posted(ready, world):  # noqa: F811
    """One clip is out on all four platforms, and each says something else about it."""
    plan(ready, *ALL)
    while posts.publish_due():
        pass
    ids = {p["platform"]: p["id"] for p in world.posts}
    assert set(ids) == set(ALL)
    world.numbers = {
        ids["youtube"]: {"viewCount": "1200", "commentCount": "0"},  # the channel hides its likes
        ids["instagram"]: {"views": 300, "likes": 30, "comments": 3, "shares": 2, "saved": 1, "ig_reels_avg_watch_time": 7500},
        ids["facebook"]: {"fb_reels_total_plays": 50, "post_video_likes_by_reaction_type": {"REACTION_LIKE": 4, "REACTION_LOVE": 1},
                          "post_video_social_actions": {"SHARE": 2}},
        ids["tiktok"]: {"view_count": 10, "like_count": 1, "comment_count": 0, "share_count": 0}}
    return ready


def make(boss, fill=True, **more):
    days = {"first_day": str(TODAY - timedelta(days=6)), "last_day": str(TODAY)}
    r = boss.ok("POST", "/reports", **{"client_id": boss.client, "title": "Weekly report", **days, **more})
    if fill:
        service.fill_due()
    return r["id"]


def page(boss, report_id):
    return boss.get(f"/reports/{report_id}")["page"]


def views(p, what="views"):
    """Of all its posts together. The page itself never adds platforms up."""
    known = [x[what] for x in p["posts"] if x[what] is not None]
    return sum(known), len(known)


def drawing(content):
    """What the PDF draws, unpacked."""
    return b"".join(zlib.decompress(m) for m in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", content, re.S) if m[:1] == b"\x78")


def test_numbers_are_the_platforms_own(posted):
    p = page(posted, make(posted))
    by = {x["platform"]: x for x in p["posts"]}
    assert by["youtube"] | {"views": 1200, "likes": None, "comments": 0, "shares": None, "saves": None, "missing": None} == by["youtube"]
    assert by["instagram"] | {"views": 300, "saves": 1, "avg_watch_s": 7.5} == by["instagram"]
    assert by["facebook"] | {"views": 50, "likes": 5, "comments": 0, "shares": 2, "saves": None} == by["facebook"]
    assert by["tiktok"] | {"views": 10, "likes": 1, "shares": 0} == by["tiktok"]
    assert p["totals"] is None  # YouTube's rules: its numbers are not added to those of others
    assert page(posted, make(posted, platform="instagram"))["totals"]["views"] == {"value": 300, "known": 1}
    youtube = next(x for x in p["platforms"] if x["platform"] == "youtube")
    assert youtube["likes"] == {"value": None, "known": 0}  # not zero


def test_missing_numbers_say_why(posted, world, db):  # noqa: F811
    ids = {p["platform"]: p["id"] for p in world.posts}
    del world.numbers[ids["instagram"]]
    world.posts = [p for p in world.posts if p["platform"] != "youtube"]
    sql(db, "UPDATE social_accounts SET status = 'needs_reconnect' WHERE platform = 'facebook'")
    sql(db, "UPDATE posts SET external_id = NULL, progress = '{}' WHERE external_id = :i", i=ids["tiktok"])
    p = page(posted, make(posted))
    why = {x["platform"]: x["missing"] for x in p["posts"]}
    assert "can't be seen" in why["youtube"] and "no numbers for it yet" in why["instagram"]
    assert "not connected" in why["facebook"] and "everyone can see" in why["tiktok"]
    assert views(p) == (0, 0)
    rows = list(csv.DictReader(io.StringIO(posted("GET", f"/reports/{make(posted)}/csv").text.lstrip("\ufeff"))))
    assert len(rows) == 4 and all(r["Views"] == "" and r["Why numbers are missing"] for r in rows)


def test_reading_numbers_is_refused_but_posting_still_works(posted, world, db):  # noqa: F811
    for p in world.posts:
        if p["platform"] == "instagram":
            world.live = {k: v for k, v in world.live.items() if v[0] != "meta"}
    p = page(posted, make(posted))
    assert "allow that" in {x["platform"]: x["missing"] for x in p["posts"]}["instagram"]
    assert sql(db, "SELECT DISTINCT status FROM social_accounts") == [("connected",)]


def test_a_platform_that_is_down_is_asked_again(posted, world, db):  # noqa: F811
    world.down.add("graph.facebook.com")
    r = make(posted)
    assert posted.get(f"/reports/{r}")["status"] == "collecting"
    assert code(posted("GET", f"/reports/{r}/pdf")) == (409, "wrong_state")
    assert code(posted("POST", f"/reports/{r}/links", name="Priya", email="priya@example.com")) == (409, "wrong_state")
    service.fill_due()  # not due yet
    assert posted.get(f"/reports/{r}")["status"] == "collecting"
    world.down.clear()
    sql(db, "UPDATE reports SET next_try_at = now()")
    service.fill_due()
    assert views(page(posted, r)) == (1560, 4)
    # In the end the report comes without them, and says so
    world.down.add("graph.facebook.com")
    r = make(posted)
    for _ in range(2):
        sql(db, "UPDATE reports SET next_try_at = now()")
        service.fill_due()
    p = page(posted, r)
    assert p["status"] == "ready" and views(p) == (1210, 2)


def test_a_report_never_changes_after_it_was_made(posted, world, db):  # noqa: F811
    r = make(posted)
    world.numbers = {}
    make(posted)
    assert views(page(posted, r)) == (1560, 4)
    assert sql(db, "SELECT count(*) FROM analytics_snapshots")[0][0] > 4


def test_only_the_days_the_campaign_and_the_platform_that_were_asked_for(posted, db):  # noqa: F811
    assert len(page(posted, make(posted, platform="youtube"))["posts"]) == 1
    c = posted.ok("POST", "/campaigns", brand_id=posted.ids["brand_id"], name="Launch")["id"]
    empty = page(posted, make(posted, campaign_id=c))
    assert empty["campaign"] == "Launch" and empty["posts"] == [] and empty["totals"]["posts"] == 0
    sql(db, "UPDATE content_projects SET campaign_id = :c", c=c)
    assert len(page(posted, make(posted, campaign_id=c))["posts"]) == 4
    # A day begins and ends on the client's clock
    posted.ok("PATCH", f"/clients/{posted.client}", timezone="Asia/Kolkata")
    sql(db, "UPDATE posts SET published_at = '2026-06-01T18:29:59Z' WHERE id IN (SELECT id FROM posts LIMIT 1)")
    first = {"first_day": "2026-06-01", "last_day": "2026-06-01"}
    second = {"first_day": "2026-06-02", "last_day": "2026-06-02"}
    assert len(page(posted, make(posted, **first))["posts"]) == 1
    assert len(page(posted, make(posted, **second))["posts"]) == 0
    sql(db, "UPDATE posts SET published_at = '2026-06-01T18:30:00Z' WHERE published_at < '2026-07-01'")
    assert len(page(posted, make(posted, **second))["posts"]) == 1


def test_what_cannot_be_a_report(posted):
    for first, last in ((TODAY, TODAY + timedelta(days=3)), (TODAY, TODAY - timedelta(days=1)), (date(2020, 1, 1), TODAY)):
        r = posted("POST", "/reports", client_id=posted.client, title="x", first_day=str(first), last_day=str(last))
        assert code(r) == (422, "invalid")
    other = client(posted, "Other")
    r = posted("POST", "/reports", client_id=other, title="x", first_day=str(TODAY), last_day=str(TODAY),
               brand_id=posted.ids["brand_id"])
    assert code(r) == (404, "not_found")


def test_a_link_shows_one_report_without_an_account(posted, browser, outbox, db):  # noqa: F811
    r = make(posted, note="A good week.")
    sent = posted.ok("POST", f"/reports/{r}/links", name="Priya", email="priya@example.com", message="Here it is.", days=5)
    mail = mails(outbox)[-1]
    assert mail["To"] == "priya@example.com" and sent["url"] in mail.get_content() and "Here it is." in mail.get_content()
    token = sent["url"].partition("#token=")[2]
    guest = browser("203.0.113.9")
    key = {"X-Report-Link": token}
    p = guest.get("/api/v1/report", headers=key)
    assert p.status_code == 200 and p.json()["note"] == "A good week." and views(p.json()) == (1560, 4)
    f = guest.get("/api/v1/report/pdf", headers=key)
    assert f.content[:5] == b"%PDF-" and f.headers["content-disposition"] == 'attachment; filename="Weekly report.pdf"'
    assert guest.get("/api/v1/report/csv", headers=key).status_code == 200
    seen = posted.get(f"/reports/{r}/links")["items"]
    assert seen[0]["opened_at"] and seen[0]["status"] == "open" and "url" not in seen[0]
    assert token not in str(sql(db, "SELECT * FROM report_links"))
    for bad in ("", "x", f"{uuid.uuid4().hex}.x", token[:-1]):
        assert code(guest.get("/api/v1/report", headers={"X-Report-Link": bad})) == (404, "link_closed")
    posted.ok("DELETE", f"/report-links/{seen[0]['id']}")
    assert code(guest.get("/api/v1/report", headers=key)) == (404, "link_closed")
    token = posted.ok("POST", f"/reports/{r}/links", name="Priya", email="priya@example.com")["url"].partition("#token=")[2]
    posted.ok("DELETE", f"/reports/{r}")
    assert code(guest.get("/api/v1/report", headers={"X-Report-Link": token})) == (404, "link_closed")


def test_clients_see_reports_when_they_were_sent(posted, hire, agency):  # noqa: F811
    r = make(posted)
    viewer = hire(posted, "vera", "viewer", [posted.client])
    other = hire(posted, "otto", "viewer", [client(posted, "Other")])
    assert viewer.get("/reports")["items"] == [] and code(viewer("GET", f"/reports/{r}")) == (404, "not_found")
    posted.ok("POST", f"/reports/{r}/links", name="Priya", email="priya@example.com")
    assert [x["id"] for x in viewer.get("/reports")["items"]] == [r]
    assert viewer("GET", f"/reports/{r}/pdf").status_code == 200
    assert other.get("/reports")["items"] == [] and code(other("GET", f"/reports/{r}")) == (404, "not_found")
    assert code(viewer("POST", f"/reports/{r}/links", name="x", email="x@example.com")) == (403, "forbidden")
    nosy = agency("other")
    nosy.org = posted.org
    assert code(nosy("GET", f"/reports/{r}")) == (404, "not_found")


def test_it_has_the_look_of_the_clients_brand_and_the_agency(posted, storage):  # noqa: F811
    brand = posted.get(f"/brands/{posted.ids['brand_id']}")
    posted.ok("PATCH", f"/brands/{brand['id']}", base_version=brand["kit_version"], kit={"colors": {"highlight": "#12AB9F"}})
    plain = pdf.draw(_of(posted, make(posted)))
    head = {"Content-Type": "image/png"}
    assert posted.c.put(f"/api/v1/orgs/{posted.org}/logo", content=png((9, 90, 200)), headers=head).json()["logo_url"]
    assert posted.c.put(f"/api/v1/orgs/{posted.org}/brands/{brand['id']}/logo", content=png((9, 90, 200)), headers=head).status_code == 200
    r = make(posted, title="निवेश रिपोर्ट 🎉", note="=1+1")
    p = page(posted, r)
    assert p["color"] == "#12AB9F" and p["brand_logo_url"] and p["agency_logo_url"]
    out = pdf.draw(_of(posted, r))
    assert out.count(b"/Subtype/Image") > plain.count(b"/Subtype/Image")
    assert b"0.07058824 0.67058825 0.62352943" in drawing(out)  # the brand's colour
    assert posted.ok("DELETE", "/logo")["logo_url"] is None


def _of(boss, report_id):
    from app.core.tenancy import tenant_session
    with tenant_session(boss.org_uuid) as s:
        return service._page(s, s.get(Report, uuid.UUID(report_id)))


def test_a_report_without_posts_says_so(posted):
    r = make(posted, first_day="2026-01-01", last_day="2026-01-31")
    p = page(posted, r)
    assert p["posts"] == [] and p["totals"]["views"] == {"value": 0, "known": 0}
    assert posted("GET", f"/reports/{r}/pdf").content[:5] == b"%PDF-"


def test_a_title_is_not_a_formula_in_excel(posted, db):  # noqa: F811
    sql(db, "UPDATE posts SET title = '=HYPERLINK(\"http://evil\")'")
    text = posted("GET", f"/reports/{make(posted)}/csv").text
    assert "'=HYPERLINK" in text and "\r\n\"=" not in text


def test_a_strange_logo_does_not_stop_the_report(posted, monkeypatch):
    p = _of(posted, make(posted))
    p.brand_logo = "org/x/logo.png"
    monkeypatch.setattr(pdf.storage, "read", lambda key: b"\x89PNG\r\n\x1a\nbroken")
    assert pdf.draw(p)[:5] == b"%PDF-"


def test_words_are_never_read_as_commands(posted):
    p = _of(posted, make(posted))
    p.report.title = p.client = '#panic("x") $ */ [ \\ `'
    p.posts[0]["title"] = '#read("/etc/passwd")'
    assert pdf.draw(p)[:5] == b"%PDF-"


def test_a_long_report_has_several_pages(posted):
    p = _of(posted, make(posted))
    p.posts = [p.posts[0] | {"title": f"{n} " + "long words " * (n % 9)} for n in range(120)]
    assert pdf.draw(p).count(b"/Type/Page/") > 3


def test_questions_are_asked_in_groups(monkeypatch):
    asked = []

    def ask(method, url, name, **kw):
        if url.endswith("/reports"):
            return 403, {}
        ids = kw["params"]["id"].split(",")
        asked.append(len(ids))
        return 200, {"items": [{"id": i, "statistics": {"viewCount": "1"}} for i in ids]}
    monkeypatch.setattr(numbers, "ask", ask)
    some = [numbers.Post(external_id=f"v{n}", progress={}, published_at=datetime.now(UTC)) for n in range(120)]
    said = numbers.read("youtube", some, numbers.Tokens("t"))
    assert asked == [50, 50, 20] and all(said[p].views == 1 for p in some)
