"""W-4: a colleague decides about one version, and comments stay with the version they were made on."""
import uuid

from pg import database, db  # noqa: F401
from test_workspaces import agency, client, hire, one_of_each, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

import pytest

from app.core.tenancy import tenant_session
from app.modules.all_models import Clip


@pytest.fixture
def crew(storage, agency, hire):
    """An owner, an editor and a reviewer of the client Acme, and a finished clip."""
    boss = agency()
    c = client(boss, "Acme", rights_attested=True)
    boss.client, boss.ids = c, one_of_each(boss, c)
    return boss, hire(boss, "ed", "editor", [c]), hire(boss, "rita", "reviewer", [c])


def more_clips(boss, n):
    with tenant_session(boss.org_uuid) as s:
        old = s.get(Clip, uuid.UUID(boss.ids["clip_id"]))
        made = [Clip(id=uuid.uuid4(), client_id=old.client_id, project_id=old.project_id, source_id=old.source_id,
                     format="vertical", start_s=0, end_s=30) for _ in range(n)]
        s.add_all(made)
        return [str(c.id) for c in made]


def stage(p):
    return p.get(f"/projects/{p.ids['project_id']}")["stage"]


def test_a_clip_goes_back_and_forth_until_it_is_approved(crew):
    boss, ed, rita = crew
    path = f"/clips/{boss.ids['clip_id']}"
    assert code(rita("POST", f"{path}/approval-requests", version=1)) == (403, "forbidden")
    assert code(ed("POST", f"{path}/approval-requests", version=2)) == (409, "version_changed")
    assert ed.ok("POST", f"{path}/approval-requests", version=1, note="Please look")["review_status"] == "internal_review"
    assert code(ed("POST", f"{path}/approval-requests", version=1)) == (409, "wrong_state")
    assert stage(boss) == "internal_review" and boss.get("/dashboard")["to_review"] == 1

    [waiting] = rita.get("/approvals")["items"]
    asked = waiting["request"]
    assert (asked["version"], asked["note"], asked["stage"], asked["decision"]) == (1, "Please look", "internal", None)
    assert waiting["clip"]["id"] == boss.ids["clip_id"] and "@" not in asked["requested_by"]
    decide = f"/approval-requests/{asked['id']}/decisions"
    seen = {"content_hash": asked["content_hash"]}
    assert code(ed("POST", decide, decision="approved", **seen)) == (403, "forbidden")
    assert code(rita("POST", decide, decision="changes_requested", **seen)) == (422, "invalid")
    assert code(rita("POST", decide, decision="approved", content_hash="0" * 64)) == (409, "version_changed")
    done = rita.ok("POST", decide, decision="changes_requested", reason="The hook is too long", **seen)
    assert done["review_status"] == "changes_requested" and stage(boss) == "production"
    assert code(rita("POST", decide, decision="approved", **seen)) == (409, "wrong_state")

    # The editor makes the next version, and only that one can be approved
    assert ed.ok("POST", f"{path}/versions", base_version=1, title="Shorter")["review_status"] == "draft"
    ed.ok("POST", f"{path}/approval-requests", version=2)
    [now, before] = rita.get(f"{path}/approval-requests")["items"]
    assert (before["status"], before["decision"]["reason"]) == ("changes_requested", "The hook is too long")
    assert now["content_hash"] != asked["content_hash"]
    done = rita.ok("POST", f"/approval-requests/{now['id']}/decisions", decision="approved", content_hash=now["content_hash"])
    assert done["review_status"] == "internal_approved"  # the client still has to agree
    assert stage(boss) == "internal_review" and rita.get("/approvals")["items"] == []
    actions = [e["action"] for e in boss.get("/audit-events")["items"]]
    assert actions[0] == "clip.approved" and "clip.changes_requested" in actions and "clip.sent_to_review" in actions


def test_an_edit_takes_the_question_back(crew):
    boss, ed, rita = crew
    path = f"/clips/{boss.ids['clip_id']}"
    ed.ok("POST", f"{path}/approval-requests", version=1)
    [asked] = rita.get(f"{path}/approval-requests")["items"]
    ed.ok("POST", f"{path}/versions", base_version=1, title="Changed while you were looking")
    assert rita.get("/approvals")["items"] == [] and stage(boss) == "production"
    assert code(rita("POST", f"/approval-requests/{asked['id']}/decisions", decision="approved",
                     content_hash=asked["content_hash"])) == (409, "version_changed")

    # Taking it back by hand, and an approval that a later edit cancels
    ed.ok("POST", f"{path}/approval-requests", version=2)
    asked = rita.get("/approvals")["items"][0]["request"]
    assert ed.ok("DELETE", f"/approval-requests/{asked['id']}")["review_status"] == "draft"
    assert code(ed("DELETE", f"/approval-requests/{asked['id']}")) == (409, "wrong_state")
    boss.ok("PATCH", f"/clients/{boss.client}", approval_policy={"internal": True, "client": False})
    ed.ok("POST", f"{path}/approval-requests", version=2)
    asked = rita.get("/approvals")["items"][0]["request"]
    assert rita.ok("POST", f"/approval-requests/{asked['id']}/decisions", decision="approved",
                   content_hash=asked["content_hash"])["review_status"] == "approved"
    assert stage(boss) == "approved"
    assert ed.ok("POST", f"{path}/versions", base_version=2, caption="New")["review_status"] == "draft"
    assert stage(boss) == "production"
    assert code(boss("PATCH", f"/clients/{boss.client}", approval_policy={"internal": False, "client": False})) == (422, "invalid")


def test_a_project_is_as_far_as_its_last_clip(crew, db):
    boss, ed, rita = crew
    two, three = more_clips(boss, 2)

    def put(clip_id, status):
        """As the end of an edit or a decision would."""
        from app.modules.review import state

        with tenant_session(boss.org_uuid) as s:
            state.set_clip(s, s.get(Clip, uuid.UUID(clip_id)), status)
        return stage(boss)
    assert put(two, "approved") == "production"
    assert put(boss.ids["clip_id"], "client_review") == "production"
    assert put(three, "rejected") == "client_review"  # it doesn't hold the others back
    assert put(boss.ids["clip_id"], "approved") == "approved"
    # By hand it can only be archived, and comes back to where its clips are
    project = f"/projects/{boss.ids['project_id']}"
    assert boss.ok("PATCH", project, stage="production")["stage"] == "approved"
    assert boss.ok("PATCH", project, stage="archived")["stage"] == "archived"
    assert put(two, "draft") == "archived"
    assert boss.ok("PATCH", project, stage="brief")["stage"] == "brief"
    put(two, "approved")
    assert put(boss.ids["clip_id"], "draft") == "production"
    boss.ok("DELETE", f"/clips/{boss.ids['clip_id']}")
    assert stage(boss) == "approved"


def test_comments_stay_with_their_version(crew, hire):
    boss, ed, rita = crew
    path = f"/clips/{boss.ids['clip_id']}"
    [first] = rita.ok("POST", f"{path}/comments", version=1, body="  Cut this  ", at_s=12.5, mentions=[ed.member])["items"]
    assert (first["body"], first["at_s"], first["version"], first["mine"], first["visibility"]) == ("Cut this", 12.5, 1, True, "internal")
    assert [m["id"] for m in first["mentions"]] == [ed.member]
    ed.ok("POST", f"{path}/versions", base_version=1, title="Next")
    # An answer from the newer version is still about the old one
    items = ed.ok("POST", f"{path}/comments", version=2, body="Done", parent_id=first["id"])["items"]
    assert [(c["version"], c["at_s"], c["mine"]) for c in items] == [(1, 12.5, False), (1, 12.5, True)]
    items = ed.ok("POST", f"{path}/comments", version=2, body="A general remark")["items"]
    assert [c["version"] for c in items] == [1, 1, 2]

    assert code(ed("POST", f"{path}/comments", version=2, body="x", at_s=99)) == (422, "invalid")
    assert code(ed("POST", f"{path}/comments", version=9, body="x")) == (404, "not_found")
    assert code(ed("POST", f"{path}/comments", version=2, body="x", parent_id=items[1]["id"])) == (404, "not_found")
    assert code(ed("POST", f"{path}/comments", version=2, body=" ")) == (422, "invalid")
    stranger = hire(boss, "sam", "editor")  # not on this client
    assert code(ed("POST", f"{path}/comments", version=2, body="x", mentions=[stranger.member])) == (404, "not_found")
    assert code(stranger("GET", f"{path}/comments")) == (404, "not_found")
    assert code(stranger("PATCH", f"/comments/{first['id']}", resolved=True)) == (404, "not_found")

    assert ed.ok("PATCH", f"/comments/{first['id']}", resolved=True)["items"][0]["resolved_at"]
    assert not ed.ok("PATCH", f"/comments/{first['id']}", resolved=False)["items"][0]["resolved_at"]
    assert code(ed("DELETE", f"/comments/{first['id']}")) == (403, "forbidden")
    rita.ok("DELETE", f"/comments/{first['id']}")
    assert [c["body"] for c in ed.get(f"{path}/comments")["items"]] == ["A general remark"]


def test_people_of_the_client_see_nothing_internal(crew, hire):
    boss, ed, rita = crew
    path = f"/clips/{boss.ids['clip_id']}"
    ed.ok("POST", f"{path}/approval-requests", version=1)
    rita.ok("POST", f"{path}/comments", version=1, body="The client will hate this")
    approver = hire(boss, "carl", "client_approver", [boss.client])
    for url in ("/approvals", path, f"{path}/comments", f"{path}/approval-requests", f"{path}/versions"):
        assert code(approver("GET", url)) == (403, "forbidden"), url


def test_decisions_can_not_be_changed_afterwards(crew, db):
    boss, ed, rita = crew
    ed.ok("POST", f"/clips/{boss.ids['clip_id']}/approval-requests", version=1)
    asked = rita.get("/approvals")["items"][0]["request"]
    rita.ok("POST", f"/approval-requests/{asked['id']}/decisions", decision="approved", content_hash=asked["content_hash"])
    from sqlalchemy import text
    from sqlalchemy.exc import ProgrammingError

    for change in ("UPDATE approval_decisions SET decision = 'rejected', reason = 'x'", "DELETE FROM approval_decisions"):
        with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(boss.org_uuid) as s:
            s.execute(text(change))
    assert sql(db, "SELECT decision, actor_label LIKE '%@%' FROM approval_decisions") == [("approved", True)]
