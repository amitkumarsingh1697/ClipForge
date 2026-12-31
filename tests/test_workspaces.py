"""F-5 and F-9: roles, members, invitations, clients and the audit log, through the API."""
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest
from pg import database, db  # noqa: F401
from web import PW, api, s3_server, storage, browser, code, join, mails, newest_token, outbox, post, sql  # noqa: F401

from fastapi.routing import APIRoute, iter_route_contexts

from app.modules.workspaces.permissions import PERMISSIONS, SYSTEM_ROLES

STAFF = ["admin", "account_manager", "content_manager", "editor", "reviewer"]


class Person:
    """A signed-in browser, inside one workspace."""
    def __init__(self, browser, outbox, name, org=None):
        self.name, self.email, self.c, self.org = name, f"{name}@example.com", browser(), org
        join(self.c, outbox, self.email)

    def __call__(self, method, path, **json):
        kw = {"json": json} if method in ("POST", "PATCH", "PUT") else {}
        return self.c.request(method, f"/api/v1/orgs/{self.org}{path}", **kw)

    def get(self, path=""):
        r = self("GET", path)
        assert r.status_code == 200, r.text
        return r.json()

    def ok(self, method, path, **json):
        r = self(method, path, **json)
        assert r.status_code in (200, 201, 202, 204), r.text
        return r.json() if r.content else None


@pytest.fixture
def person(browser, outbox, db):
    def make(name, org=None):
        sql(db, "DELETE FROM rate_limits")  # these tests make many people from one address
        return Person(browser, outbox, name, org)
    return make


@pytest.fixture
def agency(person):
    def make(name="nova"):
        owner = person(f"owner-{name}")
        r = post(owner.c, "/orgs", name=f"Agency {name}")
        assert r.status_code == 201, r.text
        owner.org = r.json()["id"]
        owner.org_uuid = uuid.UUID(owner.org)
        owner.roles = {x["key"]: x["id"] for x in owner.get("/roles")["items"]}
        return owner
    return make


@pytest.fixture
def hire(person, outbox):
    """Invite someone and have them accept. A new person confirms their account first."""
    def do(boss, name, role, clients=()):
        p = person(name)
        boss.ok("POST", "/invitations", email=p.email, role_id=boss.roles.get(role, role), client_ids=list(clients))
        r = post(p.c, "/invitations/accept", token=newest_token(outbox))
        assert r.status_code == 200, r.text
        p.org, p.member, p.roles = boss.org, r.json()["me"]["membership_id"], boss.roles
        return p
    return do


def client(boss, name, **more):
    return boss.ok("POST", "/clients", name=name, **more)["id"]


def queue_job(boss, client_id):
    """A job as an uploaded video leaves it. Returns its id."""
    from app.core.tenancy import tenant_session
    from app.modules.production import jobs
    from app.modules.production.models import Job

    subject = uuid.uuid4()
    with tenant_session(boss.org_uuid) as s:
        jobs.enqueue(s, "ingest", uuid.UUID(client_id), subject)
        return str(s.query(Job.id).filter(Job.subject_id == subject).scalar())


def one_of_each(boss, client_id):
    """A brand, a campaign, a project, a video and a clip of this client. Returns their ids by the names used in paths."""
    from app.core.tenancy import tenant_session
    from app.modules.all_models import Clip, ClipVersion, SourceVideo

    brand = boss.ok("POST", f"/clients/{client_id}/brands", name="Main")["id"]
    campaign = boss.ok("POST", "/campaigns", brand_id=brand, name="Spring")["id"]
    project = boss.ok("POST", "/projects", brand_id=brand, name="Launch", campaign_id=campaign)["id"]
    source, clip = uuid.uuid4(), uuid.uuid4()
    with tenant_session(boss.org_uuid) as s:
        s.add(SourceVideo(id=source, client_id=uuid.UUID(client_id), project_id=uuid.UUID(project), origin="upload"))
        s.flush()
        s.add(Clip(id=clip, client_id=uuid.UUID(client_id), project_id=uuid.UUID(project), source_id=source,
                   format="vertical", start_s=0, end_s=30, title="Talk", render_status="ready", engine_status="awaiting_approval"))
        s.flush()
        version = ClipVersion(id=uuid.uuid4(), clip_id=clip, version=1,
                              edit_spec={"title": "Talk", "start_s": 0, "end_s": 30}, copy={"title": "Talk"},
                              content_hash=uuid.uuid4().bytes * 2, video_key=f"v/{clip}", video_sha256=b"0" * 32,
                              bytes=1, duration_s=30, width=1080, height=1920)
        s.add(version)
        s.flush()
        s.get(Clip, clip).current_version_id = version.id
    return {"brand_id": brand, "campaign_id": campaign, "project_id": project, "source_id": str(source), "clip_id": str(clip)}


def names(p):
    return [c["name"] for c in p.get("/clients")["items"]]


# ---------------------------------------------------------------- the acceptance scenario
def test_an_invited_editor_sees_only_assigned_clients(agency, hire):
    boss = agency()
    ids = {n: client(boss, n) for n in ("Acme", "Bolt", "Core", "Dune", "Echo")}
    ed = hire(boss, "ed", "editor", [ids["Bolt"], ids["Dune"]])
    assert names(boss) == ["Acme", "Bolt", "Core", "Dune", "Echo"] and names(ed) == ["Bolt", "Dune"]
    assert ed("GET", f"/clients/{ids['Bolt']}").status_code == 200
    hidden, missing = ed("GET", f"/clients/{ids['Acme']}"), ed("GET", f"/clients/{uuid.uuid4()}")
    assert code(hidden) == code(missing) == (404, "not_found")
    assert hidden.json()["detail"] == missing.json()["detail"]

    boss.ok("PUT", f"/clients/{ids['Acme']}/team", member_ids=[ed.member])
    boss.ok("PUT", f"/clients/{ids['Bolt']}/team", member_ids=[])
    assert names(ed) == ["Acme", "Dune"]  # takes effect on the next request


def test_a_person_with_two_workspaces(agency):
    """Each request is about one of them, with its own name, plan and limits."""
    boss = agency()
    second = post(boss.c, "/orgs", name="Second")
    assert second.status_code == 201 and second.json()["name"] == "Second"
    assert boss.get()["name"] == "Agency nova" and boss.get("/usage")["plan"] == "preview"
    boss.ok("PATCH", "", name="Renamed")
    client(boss, "Acme")
    first, boss.org = boss.org, second.json()["id"]
    assert boss.get()["name"] == "Second" and names(boss) == [] and len(boss.c.get("/api/v1/orgs").json()["items"]) == 2 and first != boss.org


# ---------------------------------------------------------------- agencies can't reach each other
def all_routes(api):
    """Every route with its full path, however deep it was included."""
    return [c for c in iter_route_contexts(api.routes) if isinstance(c.original_route, APIRoute)]


def permission_checks(dependant):
    found = [dependant.call.required_permissions] if hasattr(dependant.call, "required_permissions") else []
    return found + [x for d in dependant.dependencies for x in permission_checks(d)]


def test_every_route_checks_the_session_and_the_workspace(api):
    """A new route without a check fails here."""
    public = {"/health", "/health/work", "/api/v1/auth/register", "/api/v1/auth/verify-email", "/api/v1/auth/login",
              "/api/v1/auth/password/forgot", "/api/v1/auth/password/reset", "/{path:path}",
              # These need the secret of a link instead (tests/test_portal.py)
              "/api/v1/portal", "/api/v1/portal/code", "/api/v1/portal/confirm",
              "/api/v1/portal/requests/{request_id}/decisions", "/api/v1/portal/requests/{request_id}/comments",
              "/api/v1/site",  # the public pages
              "/api/v1/webhooks/{provider}",  # signed, tests/test_billing.py
              "/api/v1/report", "/api/v1/report/pdf", "/api/v1/report/csv"}  # the same, tests/test_reports.py  # the last: the web app, when built
    from app.modules.identity.deps import signed_in

    def uses(dependant, fn):
        return dependant.call is fn or any(uses(d, fn) for d in dependant.dependencies)
    routes = all_routes(api)
    assert len(routes) > 25
    for r in routes:
        assert uses(r.dependant, signed_in) != (r.path in public), r.path
        if "{org_id}" in r.path:
            checks = permission_checks(r.dependant)
            assert len(checks) == 1, r.path
            own = r.path.endswith(("/notifications/read", "/notification-choices"))  # everyone's own business
            assert checks[0] or own or r.methods == {"GET"}, f"{r.path} changes something without a permission"


OF_A_CLIENT = {"client_id", "brand_id", "campaign_id", "project_id", "source_id", "clip_id", "upload_id", "job_id", "account_id", "connection_id",
               "post_id", "request_id", "link_id", "comment_id", "report_id", "report_link_id", "report_schedule_id", "text_id"}


def test_another_agency_gets_404_on_every_route(storage, api, agency, hire, db, monkeypatch):
    monkeypatch.setattr("app.core.traffic.Traffic._take", lambda *_: 0)  # it asks faster than one browser may
    a, b = agency("nova"), agency("rival")
    c = client(a, "Acme")
    ed = hire(a, "ed", "editor", [c])
    a.ok("POST", "/invitations", email="new@example.com", role_id=a.roles["editor"])
    upload = a.ok("POST", "/uploads", client_id=c, name="v.mp4", bytes=1000)["id"]
    theirs = {"upload_id": upload, "job_id": queue_job(a, c), **one_of_each(a, c), "client_id": c, "member_id": ed.member,
              "role_id": a.roles["editor"],
              "provider": "claude", "number": 1, "invitation_id": a.get("/invitations")["items"][0]["id"]}
    from app.core.tenancy import tenant_session
    from app.modules.all_models import Invoice, Post, Report, Subscription, SocialAccount, SocialConnection

    with tenant_session(a.org_uuid) as s:
        account = SocialAccount(id=uuid.uuid4(), client_id=uuid.UUID(c), platform="youtube", external_id="UC1", display_name="x",
                                status="needs_reconnect")
        attempt = SocialConnection(id=uuid.uuid4(), client_id=uuid.UUID(c), user_id=uuid.UUID(a.c.get("/api/v1/me").json()["user"]["id"]), provider="google",
                                   state_hash=b"x", verifier="x", expires_at=datetime.now(UTC) + timedelta(hours=1))
        s.add_all([account, attempt])
    theirs |= {"account_id": str(account.id), "connection_id": str(attempt.id)}
    path = f"/clips/{theirs['clip_id']}"
    with tenant_session(a.org_uuid) as s:
        planned = Post(id=uuid.uuid4(), client_id=uuid.UUID(c), clip_id=uuid.UUID(theirs["clip_id"]), social_account_id=account.id,
                       publish_at=datetime.now(UTC) + timedelta(days=1))
        s.add(planned)
    theirs["post_id"] = str(planned.id)
    a.ok("POST", f"{path}/approval-requests", version=1)
    theirs["request_id"] = a.get(f"{path}/approval-requests")["items"][0]["id"]
    # A's client is asked about another clip
    other = one_of_each(a, c := client(a, "Bolt"))["clip_id"]
    a.ok("PATCH", f"/clients/{c}", approval_policy={"internal": False, "client": True})
    to = {"clips": [{"clip_id": other, "version": 1}], "reviewer_name": "Priya", "reviewer_email": "priya@example.com"}
    theirs["link_id"] = a.ok("POST", f"/clients/{c}/approval-links", **to)["link"]["id"]
    c = theirs["client_id"]
    with tenant_session(a.org_uuid) as s:
        done = Report(id=uuid.uuid4(), client_id=uuid.UUID(c), title="x", first_day=date(2026, 1, 1), last_day=date(2026, 1, 2),
                      timezone="UTC", status="ready", captured_at=datetime.now(UTC))
        s.add(done)
    sent_to = a.ok("POST", f"/reports/{done.id}/links", name="Priya", email="priya@example.com")
    theirs |= {"report_id": str(done.id), "report_link_id": sent_to["link"]["id"]}
    theirs["report_schedule_id"] = a.ok("POST", "/report-schedules", client_id=c, every="week", title="x")["id"]
    with tenant_session(a.org_uuid) as s:
        paid = Subscription(id=uuid.uuid4(), plan_id="starter", provider="razorpay", external_id=uuid.uuid4().hex, pay_url="x", total=1)
        s.add(paid)
        s.flush()
        s.add(bill := Invoice(id=uuid.uuid4(), subscription_id=paid.id, external_id="x", number=uuid.uuid4().hex, description="x", net=1, total=1,
                              seller={}, buyer={}, paid_at=datetime.now(UTC)))
    theirs["invoice_id"] = str(bill.id)
    theirs["export_id"] = a.ok("POST", "/exports")["items"][0]["id"]
    theirs["comment_id"] = a.ok("POST", f"{path}/comments", version=1, body="Hm")["items"][0]["id"]
    theirs["template_id"] = a.ok("POST", "/templates", name="Fast")["id"]
    theirs["moment_id"] = theirs["source_id"]  # a real one is tried in test_live_hosted.py
    theirs["text_id"] = a.ok("POST", f"{path}/texts", kind="linkedin", body="Hello")["id"]
    bodies = {"/templates": {"name": "x"}, "/{template_id}": {"name": "x"}, "/texts": {"kind": "x", "body": "x"}, "/rewrite": {"base_version": 1},
              "/{text_id}": {"base_version": 1, "body": "x"}, "/approval": {"base_version": 1, "approved": True}, "/uploads": {"client_id": c, "name": "v.mp4", "bytes": 1}, "/parts": {"numbers": [1]}, "/clients": {"name": "x"},
              "/brands": {"name": "x"}, "/projects": {"brand_id": theirs["brand_id"], "name": "x"},
              "/campaigns": {"brand_id": theirs["brand_id"], "name": "x"}, "/{campaign_id}": {"base_version": 1},
              "/{brand_id}": {"base_version": 1, "name": "x"}, "/versions": {"base_version": 0, "title": "x"},
              "/restore": {"base_version": 0}, "/approval-links": to,
              "/client-decision": {"version": 1, "decision": "approved", "on_behalf_of": "x", "reason": "x"},
              "/approval-requests": {"version": 1}, "/{comment_id}": {"resolved": True},
              "/comments": {"version": 1, "body": "x"}, "/decisions": {"decision": "approved", "content_hash": "0" * 64},
              "/live": {"project_id": theirs["project_id"], "url": "https://videos.test/x"}, "/clips": {"start_s": 0, "end_s": 20},
              "/clips/join": {"clip_ids": [theirs["clip_id"], other]},
              "/sources": {"project_id": theirs["project_id"], "upload_id": upload},
              "/posts": {"clip_id": theirs["clip_id"], "version": 1, "accounts": [{"account_id": theirs["account_id"]}]},
              "/{post_id}": {"publish_at": (datetime.now(UTC) + timedelta(days=2)).isoformat()}, "/resolve": {"posted": True},
              "/reports": {"client_id": c, "title": "x", "first_day": "2026-01-01", "last_day": "2026-01-02"},
              "/report-schedules": {"client_id": c, "every": "week", "title": "x"}, "/{report_schedule_id}": {"active": False},
              "/links": {"name": "x", "email": "x@example.com"}, "/drive": {}, "/drive/files": {"file_ids": ["x"]}, "/sign-in": {"provider": "google"}, "/finish": {"state": "x", "code": "x"},
              "/choose": {"accounts": [{"platform": "youtube", "external_id": "UC1"}]},
              "/roles": {"name": "x", "permissions": []}, "/team": {"member_ids": []},
              "/buyer": {"name": "x", "address": "Street 1", "state": "27"}, "/checkout": {"plan_id": "starter"}, "/deletion": {"name": "x", "password": "x"},
              "/invitations": {"email": "x@example.com", "role_id": theirs["role_id"]}}
    font = next((Path(__file__).parents[1] / "app/assets/fonts").rglob("*.ttf")).read_bytes()
    routes = [(m, r.path) for r in all_routes(api) if "{org_id}" in r.path for m in r.methods]
    assert len(routes) >= 16
    for org in (a.org, b.org):  # A's workspace, and A's ids inside B's own workspace
        for method, path in routes:
            inner = path.split("{org_id}")[1]
            if org == b.org and "{" not in inner:
                continue
            body = next((v for k, v in bodies.items() if inner.endswith(k)), {})
            url = path.format(org_id=org, **theirs)
            # A provider's name is not one of A's ids. B's owner is no client (test_a_client_approver_signs_in)
            if org == b.org and ("/ai/" in inner or "/client-review/" in inner):
                continue
            sent = {"json": body}
            if inner.endswith("/pictures"):
                sent = {"content": b"x", "headers": {"Content-Type": "image/jpeg"}}
            if inner.endswith(("/logo", "/font")):
                sent = {"content": font if inner.endswith("/font") else b"x", "headers": {"Content-Type": "image/png"}}
            r = b.c.request(method, url, **(sent if method in ("POST", "PATCH", "PUT") else {}))
            assert code(r) == (404, "not_found"), (method, url, r.text)
    for path in ("campaigns", "projects", "sources", "clips", "approvals", "approval-links", "jobs", "audit-events", "reports"):
        assert b.c.get(f"/api/v1/orgs/{b.org}/{path}?client_id={c}").json()["items"] == []
    # In the same agency: whoever works for one client, or is one, reaches nothing of the others
    zen = client(a, "Zen")
    for role in ("account_manager", "client_approver", "viewer"):
        sql(db, "DELETE FROM rate_limits")
        near = hire(a, role, role, [zen])
        for method, path in routes:
            inner = path.split("{org_id}")[1]
            if not set(re.findall(r"{(\w+)}", inner)) & OF_A_CLIENT:
                continue
            body = {"body": "x"} if "/client-review/" in inner and inner.endswith("/comments") else next((v for k, v in bodies.items() if inner.endswith(k)), {})
            sent = {"json": body} if not inner.endswith(("/logo", "/font")) else {
                "content": font if inner.endswith("/font") else b"x", "headers": {"Content-Type": "image/png"}}
            if inner.endswith("/pictures"):
                sent = {"content": b"x", "headers": {"Content-Type": "image/jpeg"}}
            r = near.c.request(method, path.format(org_id=a.org, **theirs), **(sent if method in ("POST", "PATCH", "PUT") else {}))
            assert code(r) in ((404, "not_found"), (403, "forbidden")), (role, method, path, r.text)
            if role == "account_manager" and "/client-review/" not in inner:
                assert r.status_code == 404, (role, method, path, r.text)
    sql(db, "DELETE FROM clients WHERE id = CAST(:z AS uuid)", z=zen)
    # Nothing changed, and B can't pull A's people or roles into its own workspace
    assert names(a) == ["Acme", "Bolt"] and len(a.get("/members")["items"]) == 5
    assert code(b("POST", "/projects", brand_id=theirs["brand_id"], name="x")) == (404, "not_found")
    own = client(b, "Own")
    mine = one_of_each(b, own)
    assert code(b("POST", "/sources", project_id=mine["project_id"], upload_id=upload)) == (409, "rights_missing")
    b.ok("PATCH", f"/clients/{own}", rights_attested=True)
    assert code(b("POST", "/sources", project_id=mine["project_id"], upload_id=upload)) == (404, "not_found")
    assert code(b("PUT", f"/clients/{own}/team", member_ids=[ed.member])) == (404, "not_found")
    assert code(b("POST", "/invitations", email="x@example.com", role_id=a.roles["editor"])) == (404, "not_found")
    assert code(b("POST", "/invitations", email="x@example.com", role_id=b.roles["editor"], client_ids=[c])) == (404, "not_found")


def test_the_switcher_lists_only_your_own_workspaces(agency, hire):
    a, b = agency("nova"), agency("rival")
    ed = hire(a, "ed", "editor")
    listed = lambda p: [o["name"] for o in p.c.get("/api/v1/orgs").json()["items"]]  # noqa: E731
    assert (listed(a), listed(b), listed(ed)) == (["Agency nova"], ["Agency rival"], ["Agency nova"])
    a.ok("PATCH", f"/members/{ed.member}", status="suspended")
    assert listed(ed) == [] and code(ed("GET", "")) == (404, "not_found")


# ---------------------------------------------------------------- roles
# The table in docs/MULTI_TENANCY_DESIGN.md, section 2, as tests
def documented_matrix():
    from pg import ROOT

    lines = (ROOT / "docs/MULTI_TENANCY_DESIGN.md").read_text().splitlines()
    head = next(i for i, x in enumerate(lines) if x.startswith("| Permission group"))
    keys = [c.strip().lower().replace(" ", "_") for c in lines[head].strip("|").split("|")[1:]]
    out = {k: set() for k in keys}
    for row in lines[head + 2:]:
        if not row.startswith("| `"):
            break
        first, *cells = row.strip("|").split("|")
        for k, c in zip(keys, cells, strict=True):
            if "✓" in c:
                out[k] |= set(re.findall(r"`([a-z.]+)`", first))
    return out


def test_roles_match_the_documented_table():
    table = documented_matrix()
    assert table == {k: set(r.permissions) for k, r in SYSTEM_ROLES.items()}
    assert set().union(*table.values()) == PERMISSIONS


def test_what_each_role_can_do(agency, hire):
    boss = agency()
    c = client(boss, "Acme")
    can = {"/clients": [("POST", {"name": "New"}), {"admin"}],
           f"/clients/{c}": [("PATCH", {"company": "Acme Ltd"}), {"admin", "account_manager"}],
           f"/clients/{c}/team": [("GET", {}), {"admin", "account_manager"}],
           "/members": [("GET", {}), {"admin", "account_manager"}],
           "/invitations": [("GET", {}), {"admin"}],
           "/roles": [("POST", {"name": "R", "permissions": ["clips.edit"]}), {"admin"}],
           "/audit-events": [("GET", {}), {"admin"}],
           "": [("PATCH", {"timezone": "Europe/Paris"}), {"admin"}]}
    for role in [*STAFF, "client_approver", "viewer"]:
        p = hire(boss, role.replace("_", "-"), role, [c])
        assert p.get()["me"]["permissions"] == sorted(SYSTEM_ROLES[role].permissions)
        assert "Acme" in names(p)
        for path, ((method, body), allowed) in can.items():
            r = p(method, path, **body)
            assert (r.status_code < 300) if role in allowed else (code(r) == (403, "forbidden")), (role, method, path, r.text)


def test_nobody_hands_out_more_than_they_have(agency, hire):
    boss = agency()
    admin, other = hire(boss, "admin", "admin"), hire(boss, "ed", "editor")
    owner_id = next(m["id"] for m in boss.get("/members")["items"] if m["role"] == "Owner")
    forbidden = [
        ("PATCH", f"/members/{admin.member}", {"role_id": boss.roles["owner"]}),
        ("PATCH", f"/members/{owner_id}", {"role_id": boss.roles["editor"]}),
        ("PATCH", f"/members/{owner_id}", {"status": "suspended"}),
        ("DELETE", f"/members/{owner_id}", {}),
        ("POST", "/invitations", {"email": "x@example.com", "role_id": boss.roles["owner"]}),
        ("POST", "/roles", {"name": "Sneaky", "permissions": ["billing.manage"]}),
        ("PATCH", f"/roles/{boss.roles['admin']}", {"permissions": ["org.delete"]}),
    ]
    for method, path, body in forbidden:
        assert code(admin(method, path, **body)) == (403, "forbidden"), path
    assert code(boss("PATCH", f"/roles/{boss.roles['owner']}", permissions=[])) == (409, "wrong_state")
    # Within their own limits it works, client-side roles included
    admin.ok("PATCH", f"/members/{other.member}", role_id=boss.roles["client_approver"])
    assert other.get()["me"]["is_external"]


def test_a_role_cannot_mix_agency_and_client(agency):
    boss = agency()
    bad = [{"permissions": ["review.client"]}, {"permissions": ["clips.edit"], "is_external": True},
           {"permissions": ["reports.view"], "is_external": True, "all_clients": True}, {"permissions": ["root"]}]
    for role in bad:
        assert code(boss("POST", "/roles", name="R", **role)) == (422, "invalid"), role
    assert code(boss("PATCH", f"/roles/{boss.roles['editor']}", permissions=["review.client"])) == (422, "invalid")


def test_an_edited_role_applies_at_once(agency, hire):
    boss = agency()
    client(boss, "Acme")
    ed = hire(boss, "ed", "editor")
    assert code(ed("GET", "/audit-events")) == (403, "forbidden") and names(ed) == []
    boss.ok("PATCH", f"/roles/{boss.roles['editor']}", permissions=["audit.view"], all_clients=True)
    assert ed.get("/audit-events")["items"] and names(ed) == ["Acme"]


# ---------------------------------------------------------------- members
def test_there_is_always_an_owner(agency, hire):
    boss = agency()
    me = boss.get()["me"]["membership_id"]
    for method, body in (("DELETE", {}), ("PATCH", {"status": "suspended"}), ("PATCH", {"role_id": boss.roles["editor"]})):
        assert code(boss(method, f"/members/{me}", **body)) == (409, "last_owner")
    assert boss.get()["me"]["role"] == "owner"
    second = hire(boss, "second", "owner")
    boss.ok("DELETE", f"/members/{me}")
    assert code(boss("GET", "")) == (404, "not_found") and second.get()["me"]["role"] == "owner"


def test_two_owners_cannot_remove_each_other_at_once(agency, hire):
    boss = agency()
    me, second = boss.get()["me"]["membership_id"], hire(boss, "second", "owner")
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(boss, "DELETE", f"/members/{second.member}")
        b = pool.submit(second, "DELETE", f"/members/{me}")
    assert sorted((a.result().status_code, b.result().status_code)) in ([204, 404], [204, 409])
    left = boss if a.result().status_code == 204 else second
    assert left.get()["me"]["role"] == "owner"


# ---------------------------------------------------------------- invitations
def test_an_invitation_is_for_one_person_and_one_use(agency, person, outbox):
    boss, ed, thief = agency(), person("ed"), person("thief")
    boss.ok("POST", "/invitations", email="ED@example.com", role_id=boss.roles["editor"])
    assert "Agency nova" in mails(outbox)[-1]["Subject"]
    token = newest_token(outbox)
    assert code(post(thief.c, "/invitations/accept", token=token)) == (403, "wrong_account")
    assert post(ed.c, "/invitations/accept", token=token).status_code == 200
    assert code(post(ed.c, "/invitations/accept", token=token)) == (400, "link_expired")
    assert code(boss("POST", "/invitations", email="ed@example.com", role_id=boss.roles["admin"])) == (409, "already_member")


@pytest.mark.parametrize("how", ["revoked", "replaced", "expired", "other workspace", "garbage"])
def test_dead_invitations(agency, person, outbox, db, how):
    boss, ed = agency(), person("ed")
    boss.ok("POST", "/invitations", email=ed.email, role_id=boss.roles["admin"])
    token = newest_token(outbox)
    if how == "revoked":
        boss.ok("DELETE", f"/invitations/{boss.get('/invitations')['items'][0]['id']}")
        assert boss.get("/invitations")["items"] == []
    elif how == "replaced":
        boss.ok("POST", "/invitations", email=ed.email, role_id=boss.roles["viewer"])
        assert len(boss.get("/invitations")["items"]) == 1
    elif how == "expired":
        sql(db, "UPDATE invitations SET expires_at = now()")
    elif how == "other workspace":
        token = uuid.UUID(agency("rival").org).hex + "." + token.split(".")[1]
    else:
        token = "x" * 40
    assert code(post(ed.c, "/invitations/accept", token=token)) == (400, "link_expired")
    assert ed.c.get("/api/v1/orgs").json()["items"] == []


def test_the_invitation_email_carries_no_foreign_links(agency):
    boss = agency()
    for bad in ("Win at https://evil.test", "www.evil.test", "a\nBcc: x@example.com", " "):
        assert code(boss("PATCH", "", name=bad)) == (422, "invalid"), bad


# ---------------------------------------------------------------- clients
def test_client_details(agency):
    boss = agency()
    c = client(boss, "Acme", website="https://acme.example", rights_attested=True)
    got = boss.get(f"/clients/{c}")
    assert got["rights_attested_at"] and got["website"] == "https://acme.example/" and got["status"] == "active"
    assert code(boss("PATCH", f"/clients/{c}", website="javascript:alert(1)")) == (422, "invalid")
    assert code(boss("PATCH", f"/clients/{c}", timezone="Mars/Base")) == (422, "invalid")
    assert code(boss("PATCH", f"/clients/{c}", org_id=str(uuid.uuid4()))) == (422, "invalid")
    boss.ok("PATCH", f"/clients/{c}", status="archived", website=None)
    assert boss.get(f"/clients/{c}")["website"] is None
    assert names(boss) == [] and len(boss.get("/clients?status=archived")["items"]) == 1


def test_client_list_pages(agency):
    boss = agency()
    for i in range(5):
        client(boss, "Same name" if i < 3 else f"Client {i}")
    seen, cursor = [], ""
    while cursor is not None:
        page = boss.get(f"/clients?limit=2&cursor={cursor}")
        seen, cursor = seen + [c["id"] for c in page["items"]], page["next_cursor"]
    assert len(seen) == len(set(seen)) == 5
    assert code(boss("GET", "/clients?cursor=nonsense")) == (422, "invalid")


def test_who_creates_a_client_can_see_it(agency, hire):
    boss = agency()
    role = boss.ok("POST", "/roles", name="Sales", permissions=["clients.create", "clients.manage"])["id"]
    p = hire(boss, "sales", role)
    c = client(p, "Lead")
    assert names(p) == ["Lead"]
    assert code(p("PUT", f"/clients/{c}/team", member_ids=[])) == (409, "wrong_state")


# ---------------------------------------------------------------- audit log
def test_the_audit_log_tells_who_did_what(agency, hire, db):
    boss = agency()
    c = client(boss, "Acme")
    ed = hire(boss, "ed", "editor", [c])
    boss.ok("PATCH", f"/members/{ed.member}", role_id=boss.roles["reviewer"])
    boss.ok("DELETE", f"/members/{ed.member}")
    page = boss.get("/audit-events?limit=4")
    rest = boss.get(f"/audit-events?limit=100&cursor={page['next_cursor']}")
    events = page["items"] + rest["items"]
    assert [e["action"] for e in events] == ["member.removed", "member.role_changed", "member.joined", "member.invited",
                                             "client.created", "workspace.created"]
    assert events[1]["detail"] == {"before": "Editor", "after": "Reviewer"} and rest["next_cursor"] is None
    assert events[2]["actor_label"] == "Asha <ed@example.com>" and events[0]["actor_user"] != events[2]["actor_user"]
    assert [e["action"] for e in boss.get(f"/audit-events?client_id={c}")["items"]] == ["client.created"]
    assert all(ip and rid for ip, rid in sql(db, "SELECT ip, request_id FROM audit_events"))


def test_a_refused_change_is_not_logged(agency):
    boss = agency()
    before = len(boss.get("/audit-events")["items"])
    boss("DELETE", f"/members/{boss.get()['me']['membership_id']}")
    boss("PATCH", f"/clients/{uuid.uuid4()}", name="x")
    assert len(boss.get("/audit-events")["items"]) == before


# ---------------------------------------------------------------- jobs
def test_people_see_and_stop_only_the_jobs_of_their_clients(agency, hire):
    boss = agency()
    acme, zen = client(boss, "Acme"), client(boss, "Zen")
    ed, viewer = hire(boss, "ed", "editor", [acme]), hire(boss, "vic", "viewer", [acme])
    mine, other = queue_job(boss, acme), queue_job(boss, zen)
    assert [j["id"] for j in boss.get("/jobs")["items"]] == [other, mine]
    assert [j["id"] for j in boss.get(f"/jobs?client_id={acme}")["items"]] == [mine]
    assert [j["id"] for j in ed.get("/jobs")["items"]] == [mine]
    assert ed.get(f"/jobs?client_id={zen}")["items"] == []
    assert code(viewer("GET", "/jobs")) == (403, "forbidden")
    assert code(ed("POST", f"/jobs/{other}/cancel")) == (404, "not_found")

    assert code(ed("POST", f"/jobs/{mine}/retry")) == (409, "wrong_state")
    assert ed.ok("POST", f"/jobs/{mine}/cancel")["status"] == "cancelled"
    assert code(ed("POST", f"/jobs/{mine}/cancel")) == (409, "wrong_state")
    assert ed.ok("POST", f"/jobs/{mine}/retry")["status"] == "queued"
    actions = [e["action"] for e in boss.get("/audit-events")["items"]]
    assert actions[:2] == ["job.retried", "job.cancelled"]
