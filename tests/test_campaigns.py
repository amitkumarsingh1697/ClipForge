"""W-1: campaigns, who does what until when, and the list of one's own work."""
import uuid

import pytest
from pg import database, db  # noqa: F401
from test_workspaces import agency, client, hire, one_of_each, person  # noqa: F401
from web import api, browser, code, outbox  # noqa: F401


@pytest.fixture
def boss(agency):
    b = agency()
    b.client = client(b, "Acme")
    b.brand = b.ok("POST", f"/clients/{b.client}/brands", name="House")["id"]
    return b


def project(p, brand, name, **more):
    return p.ok("POST", "/projects", brand_id=brand, name=name, **more)["id"]


def test_a_campaign_and_its_projects(boss, hire):
    manager, ed = hire(boss, "mia", "content_manager", [boss.client]), hire(boss, "ed", "editor", [boss.client])
    made = manager.ok("POST", "/campaigns", brand_id=boss.brand, name="Spring launch", platforms=["youtube", "instagram"],
                      starts_on="2027-03-01", ends_on="2027-03-31", budget_minor=5_000_000, currency="INR",
                      owner_id=manager.member, brief={"goal": "Sign-ups", "pillars": ["Tips", "Stories"], "target_clips": 20})
    assert (made["status"], made["owner"]["name"], made["platforms"]) == ("active", "Asha", ["instagram", "youtube"])
    assert (made["client_id"], made["brief"]["target_clips"], made["projects"]) == (boss.client, 20, 0)
    path = f"/campaigns/{made['id']}"
    p = project(ed, boss.brand, "Episode 1", campaign_id=made["id"])
    project(ed, boss.brand, "Something else")
    assert [x["name"] for x in ed.get(f"/projects?campaign_id={made['id']}")["items"]] == ["Episode 1"]
    assert ed.get(path)["projects"] == 1
    ed.ok("PATCH", f"/projects/{p}", stage="archived")
    assert ed.get(path)["projects_done"] == 1

    # Editors work with campaigns, but don't change them
    assert code(ed("PATCH", path, base_version=1, name="Mine")) == (403, "forbidden")
    assert code(ed("POST", "/campaigns", brand_id=boss.brand, name="Mine")) == (403, "forbidden")
    changed = manager.ok("PATCH", path, base_version=1, ends_on=None, status="paused")
    assert (changed["version"], changed["ends_on"], changed["name"]) == (2, None, "Spring launch")
    assert changed["brief"]["goal"] == "Sign-ups"  # what is not sent stays
    assert code(manager("PATCH", path, base_version=1, name="Old")) == (409, "version_changed")
    manager.ok("PATCH", path, base_version=2, status="archived")
    assert boss.get("/campaigns")["items"] == [] and len(boss.get("/campaigns?status=archived")["items"]) == 1


def test_what_a_campaign_refuses(boss):
    other = client(boss, "Zen")
    theirs = one_of_each(boss, other)
    base = {"brand_id": boss.brand, "name": "X"}
    for bad in ({"starts_on": "2027-03-02", "ends_on": "2027-03-01"}, {"budget_minor": 100}, {"currency": "INR"},
                {"platforms": ["myspace"]}, {"brief": {"mood": "good"}}, {"name": ""}):
        assert code(boss("POST", "/campaigns", **base | bad)) == (422, "invalid"), bad
    assert code(boss("POST", "/projects", brand_id=boss.brand, name="x", campaign_id=theirs["campaign_id"])) == (404, "not_found")
    made = boss.ok("POST", "/campaigns", **base, starts_on="2027-03-02")
    assert code(boss("PATCH", f"/campaigns/{made['id']}", base_version=1, ends_on="2027-03-01")) == (422, "invalid")


def test_work_goes_only_to_people_of_the_client(boss, hire):
    ed, away = hire(boss, "ed", "editor", [boss.client]), hire(boss, "away", "editor")
    guest = hire(boss, "guest", "client_approver", [boss.client])
    clip = one_of_each(boss, boss.client)["clip_id"]
    assert {p["id"] for p in ed.get(f"/clients/{boss.client}/people")["items"]} == {ed.member, boss.get()["me"]["membership_id"]}
    assert code(guest("GET", f"/clients/{boss.client}/people")) == (403, "forbidden")
    assert code(away("GET", f"/clients/{boss.client}/people")) == (404, "not_found")
    for who in (away.member, guest.member, str(uuid.uuid4())):
        assert code(boss("PUT", f"/clips/{clip}/assignee", member_id=who)) == (404, "not_found")
        assert code(boss("POST", "/projects", brand_id=boss.brand, name="x", owner_id=who)) == (404, "not_found")
    got = boss.ok("PUT", f"/clips/{clip}/assignee", member_id=ed.member, due_at="2027-01-05T10:00:00Z")
    assert (got["assignee"]["id"], got["due_at"]) == (ed.member, "2027-01-05T10:00:00Z")
    got = boss.ok("PUT", f"/clips/{clip}/assignee", due_at=None)
    assert got["assignee"]["id"] == ed.member and got["due_at"] is None
    # Someone who leaves takes nothing with them
    boss.ok("DELETE", f"/members/{ed.member}")
    assert boss.get(f"/clips/{clip}")["assignee"] is None


def test_an_editors_list_shows_only_their_work_in_due_order(boss, hire):
    zen = client(boss, "Zen")
    ed, other = hire(boss, "ed", "editor", [boss.client, zen]), hire(boss, "other", "editor", [boss.client])
    day = lambda n: f"2027-01-{n:02}T10:00:00Z"  # noqa: E731
    project(boss, boss.brand, "No date", owner_id=ed.member)
    project(boss, boss.brand, "Fourth", owner_id=ed.member, due_at=day(4))
    project(boss, boss.brand, "Second", owner_id=ed.member, due_at=day(2))
    project(boss, boss.brand, "Not mine", owner_id=other.member, due_at=day(1))
    project(boss, boss.brand, "Over", owner_id=ed.member, due_at=day(1), stage="archived")
    own = one_of_each(boss, zen)
    boss.ok("PUT", f"/clips/{own['clip_id']}/assignee", member_id=ed.member, due_at=day(3))
    boss.ok("PATCH", f"/projects/{own['project_id']}", due_at=day(1))

    def mine(p):
        return [(t["project"] or t["clip"] | {"name": "clip"})["name"] for t in p.get("/work")["items"]]
    assert mine(ed) == ["Second", "clip", "Fourth", "No date"] and mine(other) == ["Not mine"] and mine(boss) == []
    boss.ok("PUT", f"/clips/{own['clip_id']}/assignee", due_at=None)
    assert mine(ed) == ["clip", "Second", "Fourth", "No date"]  # now due with its project
    assert [c["id"] for c in ed.get("/clips?mine=true")["items"]] == [own["clip_id"]] and boss.get("/clips?mine=true")["items"] == []

    # The same order, page by page
    seen, cursor = [], ""
    while cursor is not None:
        page = ed.get(f"/projects?mine=true&stage=production&sort=due&limit=2&cursor={cursor}")
        seen, cursor = seen + [x["name"] for x in page["items"]], page["next_cursor"]
    assert seen == ["Second", "Fourth", "No date"]
    # Without access to a client, its work is gone from the list
    boss.ok("PUT", f"/clients/{zen}/team", member_ids=[])
    assert mine(ed) == ["Second", "Fourth", "No date"]
