"""W-5: the client looks at what was sent to them, and decides. Nothing else of the agency can be reached."""
import re

import pytest
from pg import database, db  # noqa: F401
from test_review import crew, stage  # noqa: F401
from test_workspaces import agency, client, hire, one_of_each, person  # noqa: F401
from web import api, browser, code, mails, newest_token, outbox, s3_server, sql, storage  # noqa: F401

PRIYA = "priya@client.example"


class Guest:
    """Someone with a link, in a browser of their own."""
    def __init__(self, browser, url, ip="198.51.100.7"):
        self.c = browser(ip)
        self.c.headers["X-Approval-Link"] = url.split("#token=")[1]

    def __call__(self, method, path="", **json):
        return self.c.request(method, f"/api/v1/portal{path}", **({"json": json} if method == "POST" else {}))

    def page(self):
        r = self("GET")
        assert r.status_code == 200, r.text
        return r.json()

    def confirm(self, outbox):
        assert self("POST", "/code").status_code == 202
        sent = mails(outbox)[-1]
        assert sent["To"] == PRIYA
        r = self("POST", "/confirm", code=re.search(r"^\d{6}$", sent.get_content(), re.M)[0])
        assert r.status_code == 204, r.text
        return r


@pytest.fixture
def sent(crew, browser):
    """The clip was approved by a colleague, and sent to the client."""
    boss, ed, rita = crew
    path = f"/clips/{boss.ids['clip_id']}"
    ed.ok("POST", f"{path}/approval-requests", version=1)
    [w] = rita.get("/approvals")["items"]
    rita.ok("POST", f"/approval-requests/{w['request']['id']}/decisions", decision="approved", content_hash=w["request"]["content_hash"])
    boss.link = send(boss)
    boss.path = path
    return boss, ed, rita, Guest(browser, boss.link["url"])


def send(boss, version=1, **more):
    return boss.ok("POST", f"/clients/{boss.client}/approval-links", clips=[{"clip_id": boss.ids["clip_id"], "version": version}],
                   reviewer_name="Priya", reviewer_email=PRIYA, **more)


def status(boss):
    return boss.get(f"/clips/{boss.ids['clip_id']}")["review_status"]


def test_the_client_confirms_their_email_and_approves(sent, outbox, browser):
    boss, ed, rita, priya = sent
    assert mails(outbox)[-1]["To"] == PRIYA and newest_token(outbox) == boss.link["url"].split("#token=")[1]
    assert status(boss) == stage(boss) == "client_review"
    [link] = ed.get(f"/approval-links?clip_id={boss.ids['clip_id']}")["items"]
    assert (link["status"], link["waiting"], link["opened_at"]) == ("open", 1, None) and "url" not in link

    page = priya.page()
    [item] = page["items"]
    assert (page["agency"], page["reviewer"], page["email"], page["confirmed"]) == ("Agency nova", "Priya", "p…@client.example", False)
    assert (item["client"], item["status"], item["version"]) == ("Acme", "pending", 1) and "video_url" in item
    decide = f"/requests/{item['request_id']}/decisions"
    yes = {"decision": "approved", "content_hash": item["content_hash"]}
    assert code(priya("POST", decide, **yes)) == (403, "code_needed")
    assert code(priya("POST", f"/requests/{item['request_id']}/comments", body="Hi")) == (403, "code_needed")
    assert code(priya("POST", "/confirm", code="000000")) == (400, "wrong_code")
    r = priya.confirm(outbox)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie and "path=/api/v1/portal" in cookie
    # The code worked once, and the other browser with the same link still has to confirm
    friend = Guest(browser, boss.link["url"])
    assert friend.page()["confirmed"] is False and code(friend("POST", decide, **yes)) == (403, "code_needed")

    done = priya("POST", decide, **yes).json()["items"][0]
    assert (done["status"], done["decision"]["by"]) == ("approved", "Priya")
    assert code(priya("POST", decide, **yes)) == (409, "wrong_state")  # used
    assert status(boss) == stage(boss) == "approved"
    [newest, before] = boss.get(f"{boss.path}/approval-requests")["items"]
    assert (newest["stage"], newest["decision"]["by"], newest["decision"]["on_behalf_of"]) == ("client", "Priya", None)
    event = boss.get("/audit-events")["items"][0]
    assert (event["action"], event["actor_label"]) == ("clip.approved", f"Priya <{PRIYA}>")
    assert boss.get(f"/approval-links?client_id={boss.client}")["items"][0]["status"] == "done"

    # A changed clip cancels its approval, and the client can't open the new version with the old link
    ed.ok("POST", f"{boss.path}/versions", base_version=1, title="Changed")
    assert status(boss) == "draft" and stage(boss) == "production"
    assert priya.page()["items"][0]["version"] == 1


def test_a_change_while_the_client_looks(sent, outbox):
    boss, ed, rita, priya = sent
    priya.confirm(outbox)
    [item] = priya.page()["items"]
    ed.ok("POST", f"{boss.path}/versions", base_version=1, title="Changed")
    [now] = priya.page()["items"]
    assert (now["status"], now["video_url"], now["title"]) == ("superseded", None, item["title"])
    base = f"/requests/{item['request_id']}"
    assert code(priya("POST", f"{base}/decisions", decision="approved", content_hash=item["content_hash"])) == (409, "version_changed")
    assert code(priya("POST", f"{base}/comments", body="Hi")) == (409, "version_changed")
    # It has to go past the colleague again
    clip = {"clip_id": boss.ids["clip_id"], "version": 2}
    r = boss("POST", f"/clients/{boss.client}/approval-links", clips=[clip], reviewer_name="P", reviewer_email=PRIYA)
    assert code(r) == (409, "wrong_state") and "Changed" in r.json()["detail"]


@pytest.mark.parametrize("how", ["revoked", "expired", "deleted workspace", "made up", "another workspace"])
def test_dead_links_do_nothing(sent, db, outbox, browser, how):
    boss, ed, rita, priya = sent
    priya.confirm(outbox)
    [item] = priya.page()["items"]
    if how == "revoked":
        assert code(ed("DELETE", f"/approval-links/{boss.link['link']['id']}")) == (403, "forbidden")
        boss.ok("DELETE", f"/approval-links/{boss.link['link']['id']}")
    elif how == "expired":
        sql(db, "UPDATE approval_links SET expires_at = now()")
    elif how == "deleted workspace":
        sql(db, "UPDATE organizations SET deleted_at = now()")
    elif how == "made up":
        priya.c.headers["X-Approval-Link"] = priya.c.headers["X-Approval-Link"][:-1] + "~"
    else:
        priya.c.headers["X-Approval-Link"] = "0" * 32 + priya.c.headers["X-Approval-Link"][32:]
    answers = [priya("GET"), priya("POST", "/code"), priya("POST", "/confirm", code="123456"),
               priya("POST", f"/requests/{item['request_id']}/decisions", decision="approved", content_hash=item["content_hash"]),
               priya("POST", f"/requests/{item['request_id']}/comments", body="Hi")]
    assert {code(r) for r in answers} == {(404, "link_closed")}
    assert sql(db, "SELECT count(*) FROM approval_decisions WHERE link_id IS NOT NULL") == [(0,)]


def test_guessing_is_limited(sent, browser):
    priya = sent[3]
    assert priya("POST", "/code").status_code == 202
    tries = [priya("POST", "/confirm", code=f"{n:06}").status_code for n in range(11)]
    assert set(tries[:10]) <= {400, 204} and tries[10] == 429
    stranger = Guest(browser, "x#token=nothing", ip="192.0.2.9")
    assert [stranger("GET").status_code for _ in range(21)] == [404] * 20 + [429]
    assert [priya("POST", "/code").status_code for _ in range(5)] == [202] * 4 + [429]


def test_internal_words_never_reach_the_client(sent, outbox, browser):
    boss, ed, rita, priya = sent
    comments = f"{boss.path}/comments"
    [secret] = rita.ok("POST", comments, version=1, body="This client is difficult")["items"]
    assert code(ed("POST", comments, version=1, body="Hi", visibility="client")) == (403, "forbidden")
    boss.ok("POST", comments, version=1, body="Is the logo right?", at_s=3, visibility="client")
    [item] = priya.page()["items"]
    assert [c["body"] for c in item["comments"]] == ["Is the logo right?"] and "difficult" not in priya("GET").text
    # Not even through an answer
    r = boss("POST", comments, version=1, body="About that", visibility="client", parent_id=secret["id"])
    assert code(r) == (404, "not_found")
    priya.confirm(outbox)
    base = f"/requests/{item['request_id']}/comments"
    assert code(priya("POST", base, body="Hi", parent_id=secret["id"])) == (404, "not_found")
    [question, answer] = priya("POST", base, body="Yes", parent_id=item["comments"][0]["id"]).json()["items"][0]["comments"]
    assert (answer["author"], answer["mine"], answer["at_s"], question["mine"]) == ("Priya", True, 3, False)
    seen = [(c["body"], c["from_client"], c["visibility"]) for c in ed.get(comments)["items"]]
    assert ("Yes", True, "client") in seen and ("Is the logo right?", False, "client") in seen
    # What the client gets has none of the agency's own numbers
    assert not {"score", "engine_meta", "edit_spec", "assignee"} & set(item)


def test_only_what_was_sent_can_be_reached(sent, outbox, browser, agency):
    boss, _, _, priya = sent
    priya.confirm(outbox)
    other = agency("rival")
    c = client(other, "Bolt")
    ids = one_of_each(other, c)
    other.ok("PATCH", f"/clients/{c}", approval_policy={"internal": False, "client": True})
    url = other.ok("POST", f"/clients/{c}/approval-links", clips=[{"clip_id": ids["clip_id"], "version": 1}], reviewer_name="Priya",
                   reviewer_email=PRIYA)["url"]
    [theirs] = Guest(browser, url).page()["items"]
    [mine] = priya.page()["items"]
    assert theirs["request_id"] != mine["request_id"]
    r = priya("POST", f"/requests/{theirs['request_id']}/decisions", decision="approved", content_hash=theirs["content_hash"])
    assert code(r) == (404, "not_found")
    first = boss.get(f"{boss.path}/approval-requests")["items"][-1]  # the colleague's own review of the same clip
    r = priya("POST", f"/requests/{first['id']}/decisions", decision="approved", content_hash=first["content_hash"])
    assert code(r) == (404, "not_found")
    # A clip of another client can't be put into a link
    r = boss("POST", f"/clients/{client(boss, 'Core')}/approval-links", clips=[{"clip_id": boss.ids["clip_id"], "version": 1}],
             reviewer_name="P", reviewer_email=PRIYA)
    assert code(r) == (404, "not_found")


def test_two_people_are_asked_and_the_first_answer_counts(sent, outbox, browser):
    boss, _, _, priya = sent
    second = Guest(browser, send(boss, note="Please hurry")["url"])  # the same question, not a new one
    assert second.page()["note"] == "Please hurry"
    assert len(boss.get(f"{boss.path}/approval-requests")["items"]) == 2
    [item] = priya.page()["items"]
    decide = f"/requests/{item['request_id']}/decisions"
    priya.confirm(outbox)
    assert code(priya("POST", decide, decision="changes_requested", content_hash=item["content_hash"])) == (422, "invalid")
    priya("POST", decide, decision="changes_requested", reason="Too loud", content_hash=item["content_hash"])
    assert status(boss) == "changes_requested" and second.page()["items"][0]["decision"]["reason"] == "Too loud"


def test_what_was_said_on_the_phone_is_written_down(sent):
    boss, ed, rita, priya = sent
    said = {"version": 1, "decision": "approved", "on_behalf_of": "Priya", "reason": "On the phone, Monday 10:00"}
    assert code(ed("POST", f"{boss.path}/client-decision", **said)) == (403, "forbidden")
    [item] = priya.page()["items"]
    r = boss("POST", f"/approval-requests/{item['request_id']}/decisions", decision="approved", content_hash=item["content_hash"])
    assert code(r) == (403, "forbidden")  # not as if the client had done it
    assert code(boss("POST", f"{boss.path}/client-decision", **said | {"reason": " "})) == (422, "invalid")
    assert boss.ok("POST", f"{boss.path}/client-decision", **said)["review_status"] == "approved"
    made = boss.get(f"{boss.path}/approval-requests")["items"][0]["decision"]
    assert made["on_behalf_of"] == "Priya" and made["by"] != "Priya" and made["reason"] == said["reason"]
    assert boss.get("/audit-events")["items"][0]["detail"]["on_behalf_of"] == "Priya"


def test_a_client_approver_signs_in(sent, hire):
    boss, _, _, priya = sent
    other = client(boss, "Bolt")
    carl, bob = hire(boss, "carl", "client_approver", [boss.client]), hire(boss, "bob", "client_approver", [other])
    viewer = hire(boss, "vera", "viewer", [boss.client])
    [item] = carl.get("/client-review")["items"]
    decide = f"/client-review/{item['request_id']}/decisions"
    yes = {"decision": "approved", "content_hash": item["content_hash"]}
    assert bob.get("/client-review")["items"] == [] and code(bob("POST", decide, **yes)) == (404, "not_found")
    assert code(viewer("GET", "/client-review")) == code(boss("POST", decide, **yes)) == (403, "forbidden")
    said = carl.ok("POST", f"/client-review/{item['request_id']}/comments", body="Nice", at_s=1)["items"][0]["comments"]
    assert said[0]["mine"] and boss.get(f"{boss.path}/comments")["items"][0]["from_client"]
    assert carl.ok("POST", decide, **yes)["items"][0]["status"] == "approved" and status(boss) == "approved"


def test_who_has_to_approve_decides_the_way(crew):
    boss, ed, rita = crew
    clip = {"clips": [{"clip_id": boss.ids["clip_id"], "version": 1}], "reviewer_name": "P", "reviewer_email": PRIYA}
    url = f"/clients/{boss.client}/approval-links"
    assert code(boss("POST", url, **clip)) == (409, "wrong_state")  # a colleague comes first
    boss.ok("PATCH", f"/clients/{boss.client}", approval_policy={"internal": True, "client": False})
    assert code(boss("POST", url, **clip)) == (409, "wrong_state")
    boss.ok("PATCH", f"/clients/{boss.client}", approval_policy={"internal": False, "client": True})
    boss.ok("POST", url, **clip)
    [asked] = boss.get(f"/clips/{boss.ids['clip_id']}/approval-requests")["items"]
    assert boss.ok("DELETE", f"/approval-requests/{asked['id']}")["review_status"] == "draft"
