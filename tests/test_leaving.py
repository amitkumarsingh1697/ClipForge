"""C-4: taking everything along, deleting a workspace and an account, and the terms."""
import io
import json
import threading
import zipfile

import httpx
import pytest
from pg import ROOT, database, db  # noqa: F401
from test_billing import BUYER, buy, shop  # noqa: F401
from test_posts import ready  # noqa: F401
from test_posts import later, plan, posts
from test_review import crew  # noqa: F401
from test_social import double, double_url, world  # noqa: F401
from test_workspaces import agency, hire, person  # noqa: F401
from web import PW, api, browser, code, join, mails, outbox, post, s3_server, sql, storage  # noqa: F401

from app.core import storage as files
from app.modules.billing import subscriptions
from app.modules.leaving import export, service
from app.modules.social.platforms.base import Unavailable


def make(rounds=1):
    for _ in range(rounds):
        export.make_due(threading.Event())


def fetch(boss):
    item = boss.get("/exports")["items"][0]
    assert item["status"] == "ready", item
    r = httpx.get(boss.ok("POST", f"/exports/{item['id']}/link")["url"])
    assert "clipforge-" in r.headers["content-disposition"] and len(r.content) == item["bytes"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    return z


# ---------------------------------------------------------------- the download
def test_everything_in_one_file(ready, db, outbox):  # noqa: F811
    boss = ready
    own = b"\xff\xd8\xff\xc0\x00\x11\x08" + (1280).to_bytes(2, "big") + (720).to_bytes(2, "big") + b"a cover"
    clip = boss.get("/clips")["items"][0]["id"]
    assert boss.c.post(f"/api/v1/orgs/{boss.org}/clips/{clip}/pictures", content=own, headers={"Content-Type": "image/jpeg"}).status_code == 201
    boss.ok("POST", "/exports")
    assert code(boss("POST", "/exports")) == (409, "wrong_state")
    make()
    z = fetch(boss)
    names = z.namelist()
    video = next(n for n in names if n.endswith(".mp4"))
    assert video.startswith("clips/Acme") and z.read(video) == files.read("org/clip.mp4")
    assert video.replace(".mp4", ".jpg") in names
    assert [z.read(n) for n in names if n.startswith("covers/Acme")] == [own]
    clients = json.loads(z.read("data/clients.json"))
    assert [c["name"] for c in clients] == ["Acme"]
    assert json.loads(z.read("data/audit_events.json"))
    assert "README.txt" in names and boss.org not in "".join(names)
    # No secret, and nothing that opens a door
    everything = b"".join(z.read(n) for n in names if n.startswith("data/")).decode()
    for word in ("_hash\"", "credential", "ciphertext", "password", "verifier", "_key\""):
        assert word not in everything, word
    # After a week it is gone, and so is its file
    key = sql(db, "SELECT object_key FROM workspace_exports")[0][0]
    sql(db, "UPDATE workspace_exports SET expires_at = now()")
    make()
    assert boss.get("/exports")["items"] == []
    assert (key,) in sql(db, "SELECT object_key FROM unused_files")


def test_each_new_table_is_in_the_download_or_left_out_on_purpose():
    """A new table lands in the download by itself. This is the list to read before that: does it hold a secret?"""
    assert {t.name for t in export.tables()} == {
        "ai_runs", "analytics_snapshots", "approval_decisions", "approval_links", "approval_requests", "audit_events", "billing_accounts",
        "brands", "campaigns", "client_assignments", "clients", "clip_pictures", "clip_versions", "clips", "comments", "content_projects", "invitations",
        "invoices", "learned_models", "memberships", "post_numbers", "posts", "report_links", "report_schedules", "reports", "roles",
        "social_accounts", "source_videos", "subscriptions", "templates", "texts", "usage_records"}


def test_a_download_survives_a_restart_and_gives_up_in_the_end(ready, db, monkeypatch):  # noqa: F811
    boss = ready
    boss.ok("POST", "/exports")
    stopping = threading.Event()
    stopping.set()
    export._one(boss.org_uuid, *export._claim(boss.org_uuid), stopping)
    assert boss.get("/exports")["items"][0]["status"] == "waiting"
    monkeypatch.setattr(export, "_files", lambda s: 1 / 0)
    for _ in range(3):
        make()
        sql(db, "UPDATE workspace_exports SET next_try_at = now()")
    assert boss.get("/exports")["items"][0]["status"] == "failed"
    assert not files._s3().list_multipart_uploads(Bucket=files._bucket()).get("Uploads")
    monkeypatch.undo()


def test_only_owners_take_everything_or_delete(agency, hire):
    boss = agency()
    admin = hire(boss, "adam", "admin")
    for path, body in (("/exports", {}), ("/deletion", {"name": "x", "password": PW})):
        assert code(admin("POST", path, **body)) == (403, "forbidden")


# ---------------------------------------------------------------- a workspace
def remove(boss, **more):
    name = boss.get("")["name"]
    return boss("POST", "/deletion", **{"name": name, "password": PW, **more})


def test_a_deleted_workspace_is_out_of_reach_and_can_come_back(ready, world, db, outbox, hire):  # noqa: F811
    boss = ready
    plan(boss, "youtube", at=later())
    assert code(remove(boss, password="something else")) == (400, "wrong_password")
    assert code(remove(boss, name="Another")) == (422, "invalid")
    assert remove(boss).status_code == 200
    assert code(boss("GET", "")) == (404, "not_found")
    assert "was deleted" in mails(outbox)[-1]["Subject"] and "/account" in mails(outbox)[-1].get_content()
    assert sql(db, "SELECT DISTINCT status FROM posts") == [("cancelled",)]
    service.erase_due()
    assert sql(db, "SELECT count(*) FROM clips WHERE org_id = :o", o=boss.org)[0][0]
    mine = boss.c.get("/api/v1/me/deleted-workspaces").json()["items"]
    assert [x["id"] for x in mine] == [boss.org]
    assert boss.c.post(f"/api/v1/me/deleted-workspaces/{boss.org}/restore").status_code == 204
    assert boss.get("")["name"] == mine[0]["name"] and posts(boss) == {}
    assert boss.c.get("/api/v1/me/deleted-workspaces").json()["items"] == []


def test_only_an_owner_brings_it_back(agency, hire):
    boss = agency()
    admin = hire(boss, "adam", "admin")
    remove(boss)
    assert admin.c.get("/api/v1/me/deleted-workspaces").json()["items"] == []
    assert code(admin.c.post(f"/api/v1/me/deleted-workspaces/{boss.org}/restore")) == (404, "not_found")


def test_after_30_days_nothing_is_left_but_the_invoices(ready, world, shop, db, monkeypatch, agency):  # noqa: F811
    boss, other = ready, agency("other")
    boss.ok("PUT", "/billing/buyer", **BUYER)
    sql(db, "INSERT INTO billing_accounts (org_id) VALUES (:o) ON CONFLICT DO NOTHING", o=boss.org)
    # `shop` made the stand-in forget who signed in, which doesn't matter for giving a permission back
    buy(boss, "starter")
    sql(db, "UPDATE subscriptions SET next_check_at = now()")
    subscriptions.sync_due()
    files.put_bytes(f"org/{boss.org}/client/x/stray.mp4", b"x", "video/mp4")
    files.put_bytes(f"org/{other.org}/logo/x.png", b"x", "image/png")
    assert remove(boss).status_code == 200
    sql(db, "UPDATE organizations SET deleted_at = now() - interval '29 days' WHERE id = :o", o=boss.org)
    assert sql(db, "SELECT system_orgs_erase(:o)", o=boss.org) == [(None,)]
    sql(db, "UPDATE organizations SET deleted_at = now() - interval '31 days' WHERE id = :o", o=boss.org)
    assert boss.c.get("/api/v1/me/deleted-workspaces").json()["items"] == []

    def left():
        return sql(db, "SELECT count(*) FROM organizations WHERE id = :o", o=boss.org)[0][0]
    service.erase_due()
    assert left()  # money could still be taken: the subscription is cancelled first
    subscriptions.sync_due()
    assert list(double.w.subs.values())[-1].get("_cancel_at_end")

    monkeypatch.setattr(service.social, "give_back", lambda o: (_ for _ in ()).throw(Unavailable("down")))
    service.erase_due()
    assert left()
    monkeypatch.setattr(service.social, "give_back", GIVE_BACK)
    service.erase_due()
    assert not left()
    assert any("acme" in t for t in double.w.given_back)
    assert files.size(f"org/{boss.org}/client/x/stray.mp4") is None and files.size(f"org/{other.org}/logo/x.png") == 1
    with db.owner.begin() as c:
        for (table,) in c.exec_driver_sql("SELECT table_name FROM information_schema.columns WHERE column_name = 'org_id' "
                                          "AND table_schema = 'public'").all():
            assert c.exec_driver_sql(f"SELECT count(*) FROM {table} WHERE org_id = '{boss.org}'").scalar() == 0, table
    kept = sql(db, "SELECT number, invoice ->> 'total' FROM kept_invoices WHERE workspace = :o", o=boss.org)
    assert len(kept) == 1 and kept[0][1] == "499900"
    assert other.get("")["name"]


GIVE_BACK = service.social.give_back


def test_the_app_can_not_skip_the_30_days(agency, db):  # noqa: F811
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from app.core.tenancy import tenant_session

    boss = agency()
    for statement in ("DELETE FROM organizations", "SELECT * FROM kept_invoices", "DELETE FROM erased_workspaces"):
        with pytest.raises(DBAPIError, match="permission denied"), tenant_session(boss.org_uuid) as s:
            s.execute(text(statement))


# ---------------------------------------------------------------- an account
def test_deleting_an_account(agency, hire, db, outbox, browser):  # noqa: F811
    boss = agency()
    ed = hire(boss, "ed", "editor")
    assert code(boss.c.post("/api/v1/me/deletion", json={"password": PW})) == (409, "last_owner")
    assert code(ed.c.post("/api/v1/me/deletion", json={"password": "something else"})) == (400, "wrong_password")
    assert ed.c.post("/api/v1/me/deletion", json={"password": PW}).status_code == 204
    assert ed.c.get("/api/v1/me").status_code == 401
    assert "account was deleted" in mails(outbox)[-1]["Subject"]
    assert len(boss.get("/members")["items"]) == 1
    assert boss.get("/audit-events")["items"][0]["action"] == "member.left"
    remove(boss)  # now nobody is left who needs an owner
    assert boss.c.post("/api/v1/me/deletion", json={"password": PW}).status_code == 204


# ---------------------------------------------------------------- the terms
def test_the_terms_are_accepted_and_which_ones_is_kept(browser, db, outbox, monkeypatch):  # noqa: F811
    r = post(browser(), "/auth/register", email="a@example.com", name="A", password=PW)
    assert code(r) == (422, "invalid") and "accept_terms" in r.json()["error"]["fields"]
    join(browser(), outbox)
    version, at = sql(db, "SELECT terms_version, terms_accepted_at FROM users WHERE email = 'asha@example.com'")[0]
    assert version == "draft" and at
