"""W-8: one event sends one message, and people can turn each kind off."""
import uuid

import pytest
from pg import database, db  # noqa: F401
from test_portal import PRIYA, send
from test_review import crew  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, mails, outbox, s3_server, sql, storage  # noqa: F401

from app.core import mail
from app.core.tenancy import tenant_session
from app.modules.notifications import service


@pytest.fixture
def post(outbox, monkeypatch):
    """Sends what is due, and returns the new emails as {name: text}."""
    monkeypatch.setenv("NOTICE_DELAY_S", "0")
    mail.get_settings.cache_clear()

    def go():
        before = len(mails(outbox))
        service.send_due()
        new = [(m["To"].split("@")[0], f"{m['Subject']}\n{m.get_content()}") for m in mails(outbox)[before:]]
        assert len(new) == len(dict(new)), "somebody got two emails"
        return dict(new)
    return go


def told(p):
    return [(n["kind"], n["text"]) for n in p.get("/notifications")["items"]]


def ask(boss, ed, version=1, **more):
    return ed.ok("POST", f"/clips/{boss.ids['clip_id']}/approval-requests", version=version, **more)


def test_one_event_is_one_message(crew, post):
    boss, ed, rita = crew
    clip = f"/clips/{boss.ids['clip_id']}"
    assert post() == {}
    ask(boss, ed, note="Is the hook\nfine?")
    assert told(rita) == [("review_asked", "Asha asks you to review “Talk”")] == told(boss) and told(ed) == []
    [n] = rita.get("/notifications")["items"]
    assert (n["excerpt"], n["path"], n["read_at"]) == ("Is the hook fine?", f"clips/{boss.ids['clip_id']}/review", None)
    new = post()
    assert set(new) == {"rita", "owner-nova"} and "/clips/" in new["rita"] and "Is the hook fine?" in new["rita"]
    assert post() == {}  # nothing is sent twice

    # A mention is not also told as a comment, and the answer reaches the person who asked
    boss.ok("PUT", f"{clip}/assignee", member_id=ed.member)
    rita.ok("POST", f"{clip}/comments", version=1, body="Shorter, please", mentions=[ed.member])
    assert [k for k, _ in told(ed)] == ["mentioned", "assigned"]
    [asked] = rita.get("/approvals")["items"]
    rita.ok("POST", f"/approval-requests/{asked['request']['id']}/decisions", decision="changes_requested",
            reason="Too long", content_hash=asked["request"]["content_hash"])
    assert told(ed)[0] == ("reviewed", "Asha asks for changes to “Talk”")
    new = post()
    assert set(new) == {"ed"} and "3 things for you" in new["ed"] and new["ed"].count("https://") == 4
    # The question is answered, so nobody still has it as news
    assert boss.get("/notifications")["unread"] == 0


def test_what_was_read_or_answered_is_not_emailed(crew, post, db):
    boss, ed, rita = crew
    ask(boss, ed)
    assert rita.get("/notifications")["unread"] == 1
    rita.ok("POST", "/notifications/read", ids=[rita.get("/notifications")["items"][0]["id"]])
    assert rita.get("/notifications")["unread"] == 0 and boss.get("/notifications")["unread"] == 1
    ed.ok("POST", f"/clips/{boss.ids['clip_id']}/versions", base_version=1, title="Next")  # takes the question back
    assert boss.get("/notifications")["unread"] == 0 and post() == {}
    assert sql(db, "SELECT DISTINCT email_status FROM notifications") == [("skipped",)]


def test_every_kind_can_be_turned_off(crew, post, db):
    boss, ed, rita = crew
    kinds = {c["kind"]: c for c in rita.get("/notification-choices")["items"]}
    assert kinds["failed"] == {"kind": "failed", "app": None, "email": True} and "client_asked" not in kinds
    saved = rita.ok("PUT", "/notification-choices", items=[{"kind": "review_asked", "app": True, "email": False},
                                                           {"kind": "mentioned", "app": False, "email": True}])
    assert {"kind": "review_asked", "app": True, "email": False} in saved["items"]
    boss.ok("PUT", "/notification-choices", items=[{"kind": "review_asked", "app": False, "email": False}])
    ask(boss, ed)
    assert len(told(rita)) == 1 and told(boss) == [] and post() == {}
    ed.ok("POST", f"/clips/{boss.ids['clip_id']}/comments", version=1, body="Look", mentions=[rita.member])
    assert len(told(rita)) == 1 and set(post()) == {"rita"}
    every = [{**c, "email": False, "app": c["app"] and False} for c in rita.get("/notification-choices")["items"]]
    assert rita.ok("PUT", "/notification-choices", items=every)["items"] == every
    # Back at the defaults nothing is stored, so later defaults still reach this person
    rita.ok("PUT", "/notification-choices", items=list(kinds.values()))
    assert sql(db, "SELECT notice_choices FROM memberships WHERE id = :m", m=rita.member) == [({},)]


def test_the_client_side_hears_only_what_is_for_it(crew, hire, browser, outbox, post):
    boss, ed, rita = crew
    boss.ok("PATCH", f"/clients/{boss.client}", approval_policy={"internal": False, "client": True})
    clip = f"/clips/{boss.ids['clip_id']}"
    carl = hire(boss, "carl", "client_approver", [boss.client])
    boss.ok("POST", f"{clip}/comments", version=1, body="A difficult client", mentions=[ed.member])
    boss.ok("POST", f"{clip}/comments", version=1, body="Is the logo right?", visibility="client")
    assert told(carl) == [("agency_wrote", "Asha commented on “Talk”")]
    assert {c["kind"] for c in carl.get("/notification-choices")["items"]} == {"client_asked", "agency_wrote"}

    send(boss)
    assert told(carl)[0] == ("client_asked", "Asha asks you to approve “Talk”")
    assert carl.get("/notifications")["items"][0]["path"] == "review"
    new = post()
    assert "difficult" not in new["carl"] and "2 things" in new["carl"] and PRIYA.split("@")[0] not in new
    [item] = carl.get("/client-review")["items"]
    carl.ok("POST", f"/client-review/{item['request_id']}/comments", body="It is the old one")
    carl.ok("POST", f"/client-review/{item['request_id']}/decisions", decision="rejected", reason="Old logo",
            content_hash=item["content_hash"])
    assert [k for k, _ in told(boss)] == ["client_answered"] * 2 and told(carl)[0][0] == "client_asked"
    assert set(post()) == {"owner-nova"}


def test_someone_with_an_account_and_a_link_gets_one_email(crew, hire, outbox, post):
    boss, *_ = crew
    boss.ok("PATCH", f"/clients/{boss.client}", approval_policy={"internal": False, "client": True})
    carl = hire(boss, "carl", "client_approver", [boss.client])
    boss.ok("POST", f"/clients/{boss.client}/approval-links", reviewer_name="Carl", reviewer_email=carl.email,
            clips=[{"clip_id": boss.ids["clip_id"], "version": 1}])
    assert post() == {} and [m["To"] for m in mails(outbox)].count(carl.email) == 3  # welcome, invitation, the link


def test_people_who_left_get_nothing(crew, post):
    boss, ed, rita = crew
    ask(boss, ed)
    boss.ok("PUT", f"/clients/{boss.client}/team", member_ids=[ed.member])
    assert told(rita) == [] and set(post()) == {"owner-nova"}


def test_a_refused_email_is_tried_again_and_a_doubtful_one_is_not(crew, post, db, monkeypatch):
    boss, ed, rita = crew
    boss.ok("PUT", "/notification-choices", items=[{"kind": "review_asked", "app": False, "email": False}])
    real, status = service.send_mail, lambda: sql(db, "SELECT email_status, email_attempts FROM notifications")

    def refuse(*_):
        raise mail.NotSent("busy")

    def doubt(*_):
        raise TimeoutError
    ask(boss, ed)
    monkeypatch.setattr(service, "send_mail", refuse)
    assert post() == {} and status() == [("due", 1)]
    monkeypatch.setattr(service, "send_mail", real)
    assert post() == {}  # not before some time has passed
    sql(db, "UPDATE notifications SET email_after = now()")
    assert set(post()) == {"rita"} and status() == [("sent", 2)]

    for broken, end in ((refuse, "failed"), (doubt, "unknown")):
        sql(db, "UPDATE notifications SET email_status = 'due', email_attempts = 4, email_after = now()")
        monkeypatch.setattr(service, "send_mail", broken)
        assert post() == {} and status() == [(end, 5)]
    # The courier died while it was sending
    monkeypatch.setattr(service, "send_mail", real)
    sql(db, "UPDATE notifications SET email_status = 'sending', email_after = now()")
    assert post() == {} and status() == [("unknown", 5)]


def test_jobs_tell_who_added_the_video(crew, post, db):
    from app.modules.production import jobs

    boss, ed, rita = crew
    source, project = uuid.UUID(boss.ids["source_id"]), boss.ids["project_id"]
    boss.ok("PATCH", f"/projects/{project}", owner_id=ed.member)
    with tenant_session(boss.org_uuid) as s:
        jobs.enqueue(s, "ingest", uuid.UUID(boss.client), source)
    jobs.fail(jobs.claim("w"), "bad_video", "This file is damaged.")
    new = post()
    assert set(new) == {"ed"} and "This file is damaged." in new["ed"] and "A video could not be processed" in new["ed"]
    assert [k for k, _ in told(ed)] == ["assigned"]  # the app shows the job itself


def test_old_ones_go(crew, db):
    boss, ed, rita = crew
    ask(boss, ed)
    sql(db, "UPDATE notifications SET created_at = now() - interval '91 days' WHERE membership_id = :m", m=rita.member)
    service.forget_old()
    assert told(rita) == [] and len(told(boss)) == 1
