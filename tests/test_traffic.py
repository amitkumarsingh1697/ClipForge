"""V-1, V-3: nobody can slow the others down by asking too much, and an uptime service hears when the work stops."""
import pytest
from pg import database, db  # noqa: F401
from test_workspaces import agency, client, person, queue_job  # noqa: F401
from web import api, browser, code, join, outbox, sql  # noqa: F401

from app.core.traffic import MOST_KEPT, Allowance, Traffic


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.core.traffic.time.monotonic", lambda: now[0])
    return now


def test_one_browser_is_slowed_down_and_the_others_are_not(browser, outbox, db, clock):
    asha, ravi = browser("203.0.113.1"), browser("203.0.113.1")  # colleagues in one office
    join(asha, outbox)
    join(ravi, outbox, "ravi@example.com")
    clock[0] += 60
    answers = [asha.get("/api/v1/me") for _ in range(201)]
    assert [r.status_code for r in answers] == [200] * 200 + [429]
    assert code(answers[-1]) == (429, "rate_limited") and answers[-1].headers["Retry-After"] == "1"
    assert ravi.get("/api/v1/me").status_code == 200
    clock[0] += 1  # and it gets better by itself
    assert [asha.get("/api/v1/me").status_code for _ in range(21)] == [200] * 20 + [429]


def test_made_up_cookies_do_not_help(browser, db, clock):
    def ask(n, ip):
        return browser(ip).get("/api/v1/me", headers={"Cookie": f"__Host-clipforge={n}"}).status_code
    t = Traffic(None, whole_network=Allowance(1, 5))
    assert [bool(t._take("n:x", t.network, 0)) for _ in range(6)] == [False] * 5 + [True]
    assert ask(1, "203.0.113.9") == 401


def test_it_does_not_grow_without_end():
    t = Traffic(None)
    for n in range(MOST_KEPT + 1):
        t._take(f"b:{n}", t.browser, 1000)
    t._take("n:1", t.network, 1000)
    t._forget(1001)
    assert set(t.left) == {"n:1"}
    t._forget(2000)
    assert t.left == {}


def test_an_uptime_service_hears_when_the_work_stops(agency, browser, db):
    boss, c = agency(), browser("198.51.100.200")

    def problems():
        r = c.get("/health/work", headers={"Host": "10.0.0.5"})  # these services may ask by address
        assert r.status_code == (503 if r.json()["problems"] else 200)
        return r.json()["problems"]
    sql(db, "DELETE FROM heartbeats")
    assert problems() == ["no_worker", "no_courier"] and c.get("/health").status_code == 200
    sql(db, "INSERT INTO heartbeats (name, kind) VALUES ('w', 'worker'), ('c', 'courier')")
    assert problems() == []
    first = queue_job(boss, client(boss, "Acme"))
    assert problems() == []
    sql(db, "UPDATE processing_jobs SET run_after = now() - interval '40 minutes'")
    assert problems() == ["videos_wait"]
    sql(db, "UPDATE switches SET is_on = false WHERE id = 'processing'")  # on purpose
    assert problems() == []
    sql(db, "UPDATE switches SET is_on = true")
    queue_job(boss, client(boss, "Bolt"))
    sql(db, "UPDATE processing_jobs SET status = 'running' WHERE id = CAST(:j AS uuid)", j=first)
    sql(db, "UPDATE processing_jobs SET run_after = now() - interval '40 minutes'")
    assert problems() == []  # this customer is being served
    sql(db, "UPDATE heartbeats SET seen_at = now() - interval '5 minutes' WHERE kind = 'worker'")
    assert problems() == ["no_worker"]
