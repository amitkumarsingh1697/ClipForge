"""N-5: reports make themselves on time, once, and leave the house only when they are complete."""
import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from pg import database, db  # noqa: F401
from test_notifications import told
from test_posts import ready  # noqa: F401
from test_reports import posted  # noqa: F401
from test_review import crew, more_clips, stage  # noqa: F401
from test_social import double, double_url, world  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, mails, outbox, s3_server, sql, storage  # noqa: F401

from app.core.mail import NotSent
from app.modules.reports import schedules, service

DELHI = ZoneInfo("Asia/Kolkata")
PRIYA = {"name": "Priya", "email": "priya@example.com"}
SAM = {"name": "Sam", "email": "sam@example.com"}


def at(*when):
    return datetime(*when, tzinfo=DELHI)


@pytest.mark.parametrize("every, now, then", [
    ("week", at(2026, 12, 28, 7, 59), at(2026, 12, 28, 8)), ("week", at(2026, 12, 28, 8), at(2027, 1, 4, 8)),
    ("month", at(2026, 12, 28, 9), at(2027, 1, 1, 8)), ("month", at(2027, 1, 1, 8), at(2027, 2, 1, 8))])
def test_when_the_next_one_comes(every, now, then):
    assert schedules.next_time(every, DELHI, now) == then


def test_it_is_eight_on_the_clients_clock_all_year():
    new_york = ZoneInfo("America/New_York")
    for month in (1, 7):
        assert schedules.next_time("month", new_york, datetime(2026, month, 2, tzinfo=UTC)).astimezone(new_york).hour == 8


def test_which_days_it_is_about():
    assert schedules.period("week", date(2027, 1, 4)) == (date(2026, 12, 28), date(2027, 1, 3))
    assert schedules.period("month", date(2027, 1, 1)) == (date(2026, 12, 1), date(2026, 12, 31))


def plan(boss, **more):
    return boss.ok("POST", "/report-schedules", **{"client_id": boss.client, "every": "week", "title": "Weekly report", **more})


@pytest.fixture
def last_week(posted, db):  # noqa: F811
    """The posts went out in the last whole week, and it is time for the reports."""
    sql(db, "UPDATE posts SET published_at = date_trunc('week', now()) - interval '4 days'")
    return posted


def go(db):  # noqa: F811
    sql(db, "UPDATE report_schedules SET next_at = now() - interval '1 minute' WHERE active")
    schedules.make_due()
    service.fill_due()
    schedules.mail_due()


def test_a_report_makes_itself_and_waits_for_a_person(last_week, db, outbox):  # noqa: F811
    boss = last_week
    s = plan(boss, note="As every week.")
    assert schedules.make_due() == 0
    before = len(mails(outbox))
    go(db)
    [r] = boss.get("/reports")["items"]
    assert (r["status"], r["sent_at"], r["title"]) == ("ready", None, "Weekly report")
    page = boss.get(f"/reports/{r['id']}")["page"]
    assert len(page["posts"]) == 4 and page["note"] == "As every week."
    assert ("report_ready", "“Weekly report” for Acme is ready for you") in told(boss) and len(mails(outbox)) == before
    go(db)  # the same week again
    assert len(boss.get("/reports")["items"]) == 1
    [now] = boss.get("/report-schedules")["items"]
    assert now["id"] == s["id"] and datetime.fromisoformat(now["next_at"]) > datetime.now(UTC)


def test_a_complete_report_is_sent_by_itself(last_week, db, outbox, browser):  # noqa: F811
    boss = last_week
    plan(boss, send=True, recipients=[PRIYA, SAM])
    go(db)
    mine = {m["To"]: m.get_content() for m in mails(outbox) if "Weekly report" in m["Subject"]}
    assert set(mine) == {PRIYA["email"], SAM["email"]}
    token = re.search(r"#token=(\S+)", mine[PRIYA["email"]])[1]
    assert len(browser("203.0.113.9").get("/api/v1/report", headers={"X-Report-Link": token}).json()["posts"]) == 4
    [r] = boss.get("/reports")["items"]
    links = boss.get(f"/reports/{r['id']}/links")["items"]
    assert r["sent_at"] and {(x["name"], x["mail"]) for x in links} == {("Priya", "sent"), ("Sam", "sent")}
    assert ("report_sent", "“Weekly report” for Acme was sent to Priya, Sam") in told(boss)
    count = len(mails(outbox))
    schedules.mail_due()
    assert len(mails(outbox)) == count and token not in str(sql(db, "SELECT * FROM report_links"))


@pytest.mark.parametrize("what, why", [("lost", "The numbers of 1 of 4 posts are missing."), ("empty", "Nothing was posted in this time.")])
def test_an_incomplete_report_is_never_sent_by_itself(last_week, db, outbox, what, why):  # noqa: F811
    boss = last_week
    sql(db, "UPDATE social_accounts SET status = 'needs_reconnect' WHERE platform = 'tiktok'" if what == "lost" else
        "UPDATE posts SET published_at = now() - interval '60 days'")
    plan(boss, send=True, recipients=[PRIYA])
    go(db)
    [r] = boss.get("/reports")["items"]
    assert r["status"] == "ready" and r["sent_at"] is None and not [m for m in mails(outbox) if m["To"] == PRIYA["email"]]
    [n] = [n for n in boss.get("/notifications")["items"] if n["kind"] == "report_ready"]
    assert n["text"].endswith("was not sent. Read it first") and n["excerpt"] == why and n["path"] == f"reports/{r['id']}"


def test_mail_that_fails_is_tried_again_and_a_crash_never_sends_twice(last_week, db, outbox, monkeypatch):  # noqa: F811
    boss = last_week
    plan(boss, send=True, recipients=[PRIYA])
    real, tries = schedules.send_mail, []

    def away(*a):
        tries.append(a)
        raise NotSent("away")
    monkeypatch.setattr(schedules, "send_mail", away)
    go(db)
    link = f"/reports/{boss.get('/reports')['items'][0]['id']}/links"
    assert len(tries) == 1 and boss.get(link)["items"][0]["mail"] == "due"
    for _ in range(6):
        sql(db, "UPDATE report_links SET mail_at = now()")
        schedules.mail_due()
    assert len(tries) == schedules.TRIES and boss.get(link)["items"][0]["mail"] == "failed"
    assert ("report_ready", "“Weekly report” did not reach Priya") in told(boss)

    class Killed(BaseException):
        pass

    def killed(*a):
        real(*a)
        raise Killed
    monkeypatch.setattr(schedules, "send_mail", killed)
    sql(db, "UPDATE report_links SET mail = 'due', mail_at = now(), mail_tries = 0")
    sql(db, "DELETE FROM notifications")
    with pytest.raises(Killed):
        schedules.mail_due()
    monkeypatch.setattr(schedules, "send_mail", real)
    sql(db, "UPDATE report_links SET mail_at = now()")
    schedules.mail_due()
    assert boss.get(link)["items"][0]["mail"] == "unknown" and len([m for m in mails(outbox) if m["To"] == PRIYA["email"]]) == 1
    assert ("report_ready", "Nobody knows if “Weekly report” reached Priya") in told(boss)


def test_a_pause_a_change_and_the_end(last_week, db):  # noqa: F811
    boss = last_week
    s = plan(boss)
    path = f"/report-schedules/{s['id']}"
    assert boss.ok("PATCH", path, active=False, title=None)["active"] is False
    go(db)
    assert boss.get("/reports")["items"] == []
    sql(db, "UPDATE report_schedules SET next_at = now() - interval '3 weeks'")
    again = boss.ok("PATCH", path, active=True, title="News")
    assert again["title"] == "News" and datetime.fromisoformat(again["next_at"]) > datetime.now(UTC)  # nothing is made up for
    go(db)
    boss.ok("DELETE", path)
    assert len(boss.get("/reports")["items"]) == 1 and boss.get("/report-schedules")["items"] == []


def test_an_archived_client_gets_no_more_reports(last_week, db):  # noqa: F811
    boss = last_week
    plan(boss)
    boss.ok("PATCH", f"/clients/{boss.client}", status="archived")
    go(db)
    assert boss.get("/reports")["items"] == [] and boss.get("/report-schedules")["items"][0]["active"] is False


def test_what_is_refused(posted, hire):  # noqa: F811
    boss = posted
    base = {"client_id": boss.client, "every": "week", "title": "x"}
    for more in ({"send": True}, {"send": True, "recipients": [PRIYA, PRIYA | {"email": "Priya@Example.com"}]}):
        assert code(boss("POST", "/report-schedules", **base, **more)) == (422, "invalid")
    s = plan(boss, send=True, recipients=[PRIYA])
    assert code(boss("PATCH", f"/report-schedules/{s['id']}", recipients=[])) == (422, "invalid")
    other = client(boss, "Other")
    assert code(boss("POST", "/report-schedules", **base | {"client_id": other}, brand_id=boss.ids["brand_id"])) == (404, "not_found")
    mona = hire(boss, "mona", "account_manager", [other])
    assert mona.get("/report-schedules")["items"] == [] and code(mona("DELETE", f"/report-schedules/{s['id']}")) == (404, "not_found")
    assert code(hire(boss, "vera", "viewer", [boss.client])("GET", "/report-schedules")) == (403, "forbidden")
    for _ in range(schedules.MOST - 1):
        plan(boss)
    assert code(boss("POST", "/report-schedules", **base)) == (409, "limit")


def test_two_couriers_make_one_report(last_week, db):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor
    plan(last_week, send=True, recipients=[PRIYA])
    with ThreadPoolExecutor(3) as pool:
        for f in [pool.submit(go, db) for _ in range(3)]:
            f.result()
    assert len(last_week.get("/reports")["items"]) == 1
    assert sql(db, "SELECT mail, mail_tries FROM report_links") == [("sent", 1)]
