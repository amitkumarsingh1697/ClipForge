"""F-12: a plan's limits hold, also when requests arrive at the same moment."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from pg import database, db  # noqa: F401
from test_content import FAST, boss, brand, project, uploaded, work  # noqa: F401
from test_uploads import begin
from test_workspaces import agency, client, hire, person, queue_job  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app.core.tenancy import tenant_session
from app.modules.production import jobs


@pytest.fixture
def plan(db):
    """Puts a workspace on a plan of its own with these limits."""
    def give(p, **limits):
        import json
        sql(db, "INSERT INTO plans (id, name, limits) VALUES (:i, 'Test', :l) ON CONFLICT (id) DO UPDATE SET limits = :l",
            i=p.org, l=json.dumps(limits))
        from scripts.set_plan import set_plan
        set_plan(db.owner.url.render_as_string(hide_password=False), p.org_uuid, p.org)
    yield give
    sql(db, "TRUNCATE organizations CASCADE")
    sql(db, "DELETE FROM plans WHERE name = 'Test'")


def usage(p):
    return {x["what"]: (x["used"], x["limit"]) for x in p.get("/usage")["items"]}


def together(n, fn):
    with ThreadPoolExecutor(n) as pool:
        return sorted(pool.map(fn, range(n)))


def test_simultaneous_requests_cannot_pass_a_limit(boss, plan):
    plan(boss, clients=3, storage_gb=1)
    got = together(8, lambda i: boss("POST", "/clients", name=f"C{i}").status_code)
    assert got == [201] * 2 + [402] * 6 and usage(boss)["clients"] == (3, 3)
    size = 400 * 1024 ** 2
    got = together(6, lambda i: boss("POST", "/uploads", client_id=boss.client, name="a.mp4", bytes=size).status_code)
    assert got == [201] * 2 + [402] * 4 and usage(boss)["storage_gb"] == (0.79, 1)
    r = boss("POST", "/clients", name="More")
    assert code(r) == (402, "plan_limit") and "3 active clients" in r.json()["error"]["message"]


def test_archived_clients_make_room(boss, plan):
    plan(boss, clients=1)
    boss.ok("PATCH", f"/clients/{boss.client}", status="archived")
    client(boss, "Zen")
    assert code(boss("PATCH", f"/clients/{boss.client}", status="active")) == (402, "plan_limit")
    boss.ok("PATCH", f"/clients/{boss.client}", name="Renamed")


def test_seats(boss, hire, plan):
    plan(boss, seats=2)
    ed = hire(boss, "ed", "editor")
    assert usage(boss)["seats"] == (2, 2)
    invite = {"email": "new@example.com", "role_id": boss.roles["editor"]}
    assert code(boss("POST", "/invitations", **invite)) == (402, "plan_limit")
    vic = hire(boss, "vic", "viewer")  # the client's people are free
    assert code(boss("PATCH", f"/members/{vic.member}", role_id=boss.roles["editor"])) == (402, "plan_limit")
    boss.ok("PATCH", f"/members/{ed.member}", status="suspended")
    boss.ok("POST", "/invitations", **invite)
    boss.ok("POST", "/invitations", **invite)  # replaces the first one
    assert usage(boss)["seats"] == (2, 2)
    assert code(boss("PATCH", f"/members/{ed.member}", status="active")) == (402, "plan_limit")
    assert code(ed("GET", "/usage")) == (404, "not_found") and code(vic("GET", "/usage")) == (403, "forbidden")


def test_processing_minutes(boss, plan, sample_video, db):
    plan(boss, processing_minutes=2)
    p = project(boss, brand(boss)["id"], options=FAST)
    data = sample_video.read_bytes()  # 1.5 minutes
    first, second = (boss.ok("POST", "/sources", project_id=p, upload_id=uploaded(boss, data))["id"] for _ in range(2))
    assert work() == 3
    assert boss.get(f"/sources/{first}")["status"] == "ready"
    refused = boss.get(f"/sources/{second}")
    assert refused["status"] == "failed" and "2 minutes of video a month" in refused["error"]
    assert usage(boss)["processing_minutes"] == (1.5, 2)
    [job] = [j for j in boss.get("/jobs")["items"] if j["subject_id"] == second]
    assert job["error_code"] == "plan_limit"
    [(seconds,)] = sql(db, "SELECT quantity FROM usage_records WHERE metric = 'render_seconds'")
    assert seconds > 0

    plan(boss, processing_minutes=3.1)  # after an upgrade it can be tried again
    boss.ok("POST", f"/jobs/{job['id']}/retry")
    assert work() == 2 and usage(boss)["processing_minutes"][0] == 3
    plan(boss, processing_minutes=3)
    assert code(boss("POST", "/sources", project_id=p, upload_id=uploaded(boss))) == (402, "plan_limit")
    sql(db, "UPDATE usage_records SET occurred_at = now() - interval '32 days'")
    assert usage(boss)["processing_minutes"][0] == 0


def test_parallel_jobs(boss, plan):
    plan(boss, parallel_jobs=2)
    for _ in range(5):
        queue_job(boss, boss.client)
    leases = together(5, lambda i: jobs.claim(str(i)) is not None)
    assert leases == [False] * 3 + [True] * 2


def test_the_app_cannot_change_plans_or_the_count(boss):
    from sqlalchemy import text
    from sqlalchemy.exc import ProgrammingError

    for query in ("UPDATE organizations SET plan_id = 'enterprise'", "UPDATE plans SET limits = '{}'",
                  "INSERT INTO plans (id, name, limits) VALUES ('x', 'x', '{}')", "DELETE FROM usage_records",
                  "UPDATE usage_records SET quantity = 0"):
        with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(boss.org_uuid) as s:
            s.execute(text(query))


def test_the_plan_is_shown(boss):
    got = boss.get("/usage")
    assert got["plan_name"] == "Preview" and usage(boss)["clients"] == (1, 10)
    begin(boss)
    assert usage(boss)["storage_gb"][0] == 0.04
