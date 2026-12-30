"""C-3: the area of the people who run ClipForge."""
import base64
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest
from pg import ROOT, database, db  # noqa: F401
from sqlalchemy.exc import DBAPIError
from sqlalchemy import text
from test_billing import boss, buy, shop  # noqa: F401
from test_posts import ready  # noqa: F401
from test_posts import later, plan
from test_review import crew  # noqa: F401
from test_social import double_url, world  # noqa: F401
from test_workspaces import agency, hire, person  # noqa: F401
from web import api, browser, code, join, outbox, post, s3_server, sql, storage  # noqa: F401

from app.core import running
from app.core.db import global_session
from app.modules.platform import service
from app.modules.posts.service import publish_due
from app.modules.production import jobs

spec = importlib.util.spec_from_file_location("make_admin", Path(ROOT) / "scripts/make_admin.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)
PAGES = ("overview", "workspaces", "people", "payments", "jobs", "log")


@pytest.fixture
def admin(database, db, api, browser, outbox):  # noqa: F811
    """Signed in, and allowed. The area is still closed."""
    c = browser("203.0.113.77")
    join(c, outbox, "root@example.com")
    c.secret = script.make_admin(database.migrator, "root@example.com")
    c.step = int(time.time()) // 30
    return c


def unlock(c, step=0):
    return post(c, "/admin/open", code=service.code(c.secret, c.step + step))


def get(c, path):
    r = c.get(f"/api/v1/admin{path}")
    assert r.status_code == 200, r.text
    return r.json()


def test_codes_are_what_authenticator_apps_show():
    secret = base64.b32encode(b"12345678901234567890").decode()  # the published example, RFC 6238, appendix B
    assert [service.code(secret, t // 30) for t in (59, 1111111109, 2000000000)] == ["287082", "081804", "279037"]


def test_only_with_a_fresh_code(admin, person, browser, db, database):  # noqa: F811
    other = person("asha").c
    for p in PAGES:
        assert other.get(f"/api/v1/admin/{p}").status_code == 404
        assert code(admin.get(f"/api/v1/admin/{p}")) == (403, "code_needed")
    assert post(other, "/admin/open", code="123456").status_code == 404
    assert code(unlock(admin, step=-50)) == (422, "wrong_code")
    assert unlock(admin).status_code == 204
    for p in PAGES:
        get(admin, f"/{p}")
    assert code(unlock(admin)) == (422, "wrong_code"), "a code works once"
    # Another browser of the same person has to enter a code of its own
    from web import PW
    second = browser("203.0.113.78")
    r = post(second, "/auth/login", email="root@example.com", password=PW)
    second.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    assert code(second.get("/api/v1/admin/overview")) == (403, "code_needed")
    sql(db, "UPDATE sessions SET admin_until = now()")
    assert code(admin.get("/api/v1/admin/overview")) == (403, "code_needed")
    script.make_admin(database.migrator, "root@example.com", remove=True)
    assert admin.get("/api/v1/admin/overview").status_code == 404


def test_guessing_codes_is_slow(admin):
    assert [unlock(admin, -99).status_code for _ in range(6)] == [422] * 5 + [429]


def test_the_app_cannot_make_an_administrator(admin):
    for change in ("UPDATE users SET is_platform_admin = true", "UPDATE users SET disabled_at = NULL", "UPDATE sessions SET admin_until = now()",
                   "UPDATE admin_keys SET last_step = 0", "UPDATE switches SET is_on = true", "SELECT * FROM admin_events",
                   "SELECT admin_overview(gen_random_uuid())", "SELECT admin_check(gen_random_uuid())"):
        with pytest.raises(DBAPIError) as e, global_session() as s:
            s.execute(text(change))
        assert e.value.orig.sqlstate == "42501", change


def test_numbers_and_accounts_but_no_content(ready, admin, db):  # noqa: F811
    boss = ready
    unlock(admin)
    plan(boss, "youtube", at=later(1))
    sql(db, "INSERT INTO processing_jobs (org_id, client_id, kind, subject_id, status, idempotency_key, error_code, error, finished_at)"
            " SELECT org_id, client_id, 'ingest', id, 'failed', 'x', 'unreadable', 'Secret plan.mp4 is broken', now() FROM source_videos LIMIT 1")
    o = get(admin, "/overview")
    assert o["workspaces"] == 1 and o["storage_bytes"] > 0 and o["accounts"] and o["jobs"][0]["failed"] == 1
    w, = get(admin, "/workspaces?q=" + boss.org)["items"]
    assert w["owners"] and w["clients"] == 1 and w["failed_jobs"] == 1
    assert boss.get("/usage")["items"][3]["used"] == round(w["storage_bytes"] / 1024 ** 3, 2), "the same count as for the workspace"
    assert get(admin, "/jobs")["items"][0]["error_code"] == "unreadable"
    everything = json.dumps([get(admin, f"/{p}") for p in PAGES])
    for word in ("Acme", "Secret plan", "clip.mp4", "org/", "password", "token"):
        assert word not in everything, word


def test_blocking_a_person(admin, person, browser):  # noqa: F811
    c = person("asha").c
    unlock(admin)
    p, = get(admin, "/people?q=asha%40")["items"]
    url = f"/api/v1/admin/people/{p['id']}/blocked"
    assert admin.put(url, json={"blocked": True}).status_code == 204
    assert c.get("/api/v1/me").status_code == 401
    assert get(admin, "/people?q=asha%40")["items"][0]["blocked_at"]
    assert admin.put(url, json={"blocked": False}).status_code == 204
    assert c.get("/api/v1/me").status_code == 401, "they have to sign in again"
    me, = get(admin, "/people?q=root%40")["items"]
    assert code(admin.put(f"/api/v1/admin/people/{me['id']}/blocked", json={"blocked": True})) == (409, "not_possible")
    actions = [(x["action"], x["subject"]) for x in get(admin, "/log")["items"]]
    assert ("blocked", p["email"]) in actions and ("unblocked", p["email"]) in actions and ("searched_people", "asha@") in actions
    assert actions[-1] == ("made_admin", "root@example.com")


def test_the_switches_stop_what_they_say(ready, admin, browser, db):  # noqa: F811
    unlock(admin)

    def turn(which, on):
        assert admin.put(f"/api/v1/admin/switches/{which}", json={"is_on": on}).status_code == 204
    body = dict(email="new@example.com", name="New", password="correct horse battery", accept_terms=True)
    turn("registration", False)
    assert code(post(browser("203.0.113.9"), "/auth/register", **body)) == (403, "registration_closed")
    assert browser().get("/api/v1/site").json()["open"] is False
    turn("registration", True)
    assert post(browser("203.0.113.9"), "/auth/register", **body).status_code == 202

    plan(ready, "youtube", at=later(1))
    sql(db, "UPDATE posts SET publish_at = now()")
    turn("publishing", False)
    assert publish_due() == 0
    turn("publishing", True)
    assert publish_due() == 1

    sql(db, "INSERT INTO processing_jobs (org_id, client_id, kind, subject_id, idempotency_key)"
            " SELECT org_id, client_id, 'ingest', id, 'y' FROM source_videos LIMIT 1")
    turn("processing", False)
    assert jobs.claim("w") is None
    turn("processing", True)
    assert jobs.claim("w")


def test_who_runs(admin, db):
    unlock(admin)
    stopping = threading.Event()
    t = running.report_running("w-1", "worker", stopping)
    for _ in range(50):
        if found := get(admin, "/overview")["processes"]:
            break
        time.sleep(0.1)
    assert [(p["name"], p["alive"]) for p in found] == [("w-1", True)]
    sql(db, "UPDATE heartbeats SET seen_at = now() - interval '5 minutes'")
    assert get(admin, "/overview")["processes"][0]["alive"] is False
    stopping.set()
    t.join(5)
    assert get(admin, "/overview")["processes"] == []


def test_a_payment_after_the_end_is_shown(boss, admin, db):  # noqa: F811
    unlock(admin)
    sql(db, "UPDATE billing_accounts SET trial_ends_at = now()")  # so that the first payment is due at once
    buy(boss, "starter")
    row, = get(admin, "/payments")["items"]
    assert row["plan"] == "Agency Starter" and not row["refund"]
    sql(db, "UPDATE subscriptions SET cancelled_at = now() - interval '1 day', status = 'cancelled'")
    assert get(admin, "/payments")["items"][0]["refund"] is True


def test_a_new_master_key_reaches_the_administrators(admin, monkeypatch):
    from app.config import get_settings
    old = get_settings().credential_keys
    new = f"k2:{base64.b64encode(b'2' * 32).decode()}"
    monkeypatch.setenv("CREDENTIAL_KEYS", f"{new},{old}")
    get_settings.cache_clear()
    assert (service.rotate(), service.rotate()) == (1, 0)
    monkeypatch.setenv("CREDENTIAL_KEYS", new)
    get_settings.cache_clear()
    assert unlock(admin).status_code == 204
