"""W-6: accounts are connected per client, and a permission that is gone is noticed before posting time."""
import sys
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pg import ROOT, database, db  # noqa: F401
from test_notifications import post, told  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, outbox, sql  # noqa: F401

sys.path.insert(0, str(ROOT / "scripts"))
import platform_double as double  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.modules.social import service  # noqa: E402
from app.modules.social.platforms import base  # noqa: E402

ALL = ["youtube", "instagram", "facebook", "tiktok"]


@pytest.fixture(scope="session")
def double_url():
    server = double.serve(0)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True


@pytest.fixture
def world(double_url, monkeypatch):
    for k, v in {**double.SETTINGS, "PLATFORMS_TEST_URL": double_url}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    double.reset()
    return double.w


def sign_in(p, client_id, provider, login):
    """What the browser does: go to the platform, agree, and come back. Returns the answer's parameters."""
    url = p.ok("POST", f"/clients/{client_id}/social-accounts/sign-in", provider=provider)["url"]
    r = httpx.get(f"{url}&login={login}")
    assert r.status_code == 302 and r.headers["location"].startswith("https://app.clipforge.test/connect?")
    return {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}


def connect(p, client_id, provider, login, only=None):
    found = p.ok("POST", "/social-connections/finish", **sign_in(p, client_id, provider, login))
    picks = [{"platform": a["platform"], "external_id": a["external_id"]} for a in found["accounts"]
             if only is None or a["platform"] in only]
    return p.ok("POST", f"/social-connections/{found['id']}/choose", accounts=picks)["items"]


def accounts(p, client_id):
    return {a["platform"]: a for a in p.get(f"/social-accounts?client_id={client_id}")["items"]}


def due(db):
    sql(db, "UPDATE social_accounts SET next_check_at = now()")
    service.check_due()


def test_every_platform_can_be_connected(world, agency, db):
    boss = agency()
    acme = client(boss, "Acme")
    for provider in ("google", "meta", "tiktok"):
        connect(boss, acme, provider, "acme")
    found = accounts(boss, acme)
    assert {k: a["display_name"] for k, a in found.items()} == {
        "youtube": "acme TV", "facebook": "acme Page", "instagram": "@acme", "tiktok": "acme on TikTok"}
    assert found["youtube"]["expires_at"] is None and found["facebook"]["expires_at"] and found["tiktok"]["expires_at"]
    # No secret in an answer, none readable in the database, and none left over from the sign-ins
    assert "access-" not in str(found) and "token" not in str(found).lower()
    rows = sql(db, "SELECT ciphertext, wrapped_key FROM credentials")
    assert len(rows) == 4 and not any(b"acme" in bytes(c) + bytes(k) for c, k in rows)
    assert sql(db, "SELECT count(*) FROM social_connections") == [(0,)]
    assert [e["action"] for e in boss.get("/audit-events")["items"]].count("account.connected") == 4


def test_only_who_started_it_can_finish_it_and_only_once(world, agency, hire, db):
    boss, rival = agency("nova"), agency("rival")
    acme = client(boss, "Acme")
    mia = hire(boss, "mia", "account_manager", [acme])
    back = sign_in(boss, acme, "google", "acme")
    for p in (mia, rival):
        assert code(p("POST", "/social-connections/finish", **back)) == (404, "sign_in_closed")
    assert code(boss("POST", "/social-connections/finish", state=back["state"] + "x", code="c")) == (404, "sign_in_closed")
    found = boss.ok("POST", "/social-connections/finish", **back)
    assert code(boss("POST", "/social-connections/finish", **back)) == (404, "sign_in_closed")
    pick = {"accounts": [{"platform": "youtube", "external_id": "UC-acme"}]}
    assert code(mia("POST", f"/social-connections/{found['id']}/choose", **pick)) == (404, "not_found")
    wrong = {"accounts": [{"platform": "youtube", "external_id": "UC-other"}]}
    assert code(boss("POST", f"/social-connections/{found['id']}/choose", **wrong)) == (404, "not_found")
    boss.ok("POST", f"/social-connections/{found['id']}/choose", **pick)

    late = sign_in(boss, acme, "google", "acme")
    sql(db, "UPDATE social_connections SET expires_at = now()")
    assert code(boss("POST", "/social-connections/finish", **late)) == (404, "sign_in_closed")
    service.forget_old()
    assert sql(db, "SELECT count(*) FROM social_connections") == [(0,)]


def test_an_unfinished_choice_leaves_no_secret(world, agency, db):
    boss = agency()
    boss.ok("POST", "/social-connections/finish", **sign_in(boss, client(boss, "Acme"), "meta", "acme"))
    assert sql(db, "SELECT count(*) FROM credentials") == [(1,)]
    sql(db, "UPDATE social_connections SET expires_at = now()")
    service.forget_old()
    assert sql(db, "SELECT count(*) FROM credentials") == [(0,)]


def test_what_is_missing_is_said(world, agency, monkeypatch):
    boss = agency()
    acme = client(boss, "Acme")
    world.scopes["half"] = "https://www.googleapis.com/auth/youtube.readonly"
    r = boss("POST", "/social-connections/finish", **sign_in(boss, acme, "google", "half"))
    assert code(r) == (422, "platform_refused") and "tick every box" in r.json()["detail"]
    for provider in ("google", "meta"):
        assert code(boss("POST", "/social-connections/finish", **sign_in(boss, acme, provider, "nobody"))) == (422, "no_accounts")
    back = sign_in(boss, acme, "tiktok", "acme")
    world.down.add("open.tiktokapis.com")
    assert code(boss("POST", "/social-connections/finish", **back)) == (502, "platform_refused")

    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "")
    get_settings.cache_clear()
    assert [p["provider"] for p in boss.get("/social-accounts")["providers"] if p["configured"]] == ["google", "meta"]
    assert code(boss("POST", f"/clients/{acme}/social-accounts/sign-in", provider="tiktok")) == (503, "not_configured")
    monkeypatch.setenv("PLATFORMS_TEST_URL", "https://evil.example")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        base.address("https://graph.facebook.com/me")


def test_a_channel_belongs_to_one_client(world, agency, hire):
    boss = agency()
    acme, bolt = client(boss, "Acme"), client(boss, "Bolt")
    connect(boss, acme, "google", "acme")
    found = boss.ok("POST", "/social-connections/finish", **sign_in(boss, bolt, "google", "acme"))
    pick = {"accounts": [{"platform": "youtube", "external_id": "UC-acme"}]}
    assert code(boss("POST", f"/social-connections/{found['id']}/choose", **pick)) == (409, "already_connected")
    first = accounts(boss, acme)["youtube"]["id"]
    ed, mia = hire(boss, "ed", "editor", [acme]), hire(boss, "mia", "account_manager", [bolt])
    assert "youtube" in accounts(ed, acme) and code(ed("DELETE", f"/social-accounts/{first}")) == (403, "forbidden")
    assert accounts(mia, acme) == {} and code(mia("DELETE", f"/social-accounts/{first}")) == (404, "not_found")
    boss.ok("DELETE", f"/social-accounts/{first}")
    assert accounts(boss, acme) == {}
    boss.ok("POST", f"/social-connections/{found['id']}/choose", **pick)
    assert accounts(boss, bolt)["youtube"]["display_name"] == "acme TV"


@pytest.mark.parametrize(("provider", "platforms"), [("google", {"youtube"}), ("meta", {"instagram", "facebook"}), ("tiktok", {"tiktok"})])
def test_a_withdrawn_permission_is_noticed_and_told_once(world, agency, hire, db, post, provider, platforms):
    boss = agency()
    acme = client(boss, "Acme")
    ed = hire(boss, "ed", "editor", [acme])
    connect(boss, acme, provider, "acme")
    due(db)
    assert {a["status"] for a in accounts(boss, acme).values()} == {"connected"} and told(boss) == []
    world.revoked.add("acme")
    due(db)
    due(db)
    found = accounts(boss, acme)
    assert set(found) == platforms and {a["status"] for a in found.values()} == {"needs_reconnect"}
    assert "any more" in found[min(platforms)]["last_error"]
    assert [k for k, _ in told(boss)] == ["account_broken"] * len(platforms) and told(ed) == []
    assert set(post()) == {"owner-nova"}
    # Connecting again repairs the same account, and the message is over
    world.revoked.clear()
    again = connect(boss, acme, provider, "acme")
    assert {a["id"] for a in again} == {a["id"] for a in found.values()} and boss.get("/notifications")["unread"] == 0
    assert sql(db, "SELECT count(*) FROM credentials") == [(len(platforms),)]


def test_a_platform_that_is_down_is_no_withdrawn_permission(world, agency, db):
    boss = agency()
    acme = client(boss, "Acme")
    connect(boss, acme, "google", "acme")
    world.down.add("www.googleapis.com")
    due(db)
    a = accounts(boss, acme)["youtube"]
    assert a["status"] == "connected" and "not available" in a["last_error"] and told(boss) == []
    world.down.clear()
    assert boss.ok("POST", f"/social-accounts/{a['id']}/check")["last_error"] is None


def test_an_end_date_is_told_a_week_before(world, agency, db):
    boss = agency()
    acme = client(boss, "Acme")
    connect(boss, acme, "meta", "acme", only=["facebook"])
    due(db)
    assert told(boss) == []
    soon = datetime.now(UTC) + timedelta(days=5)
    world.meta_ends["acme"] = int(soon.timestamp())
    due(db)
    due(db)
    assert told(boss) == [("account_broken", f"Connect Facebook “acme Page” again before {soon:%-d %B}")]
    assert accounts(boss, acme)["facebook"]["status"] == "connected"
    world.meta_ends["acme"] = 1
    due(db)
    assert [t for _, t in told(boss)] == ["Facebook “acme Page” has to be connected again"]


def test_old_tokens_are_renewed(world, agency, db, monkeypatch):
    """TikTok gives a new refresh token each time, and the old one stops working."""
    boss = agency()
    acme = client(boss, "Acme")
    for provider in ("google", "tiktok"):
        connect(boss, acme, provider, "acme")
    monkeypatch.setattr(base.Tokens, "fresh", lambda self: False)
    for _ in range(3):
        due(db)
    assert {a["status"] for a in accounts(boss, acme).values()} == {"connected"}
    _, now = service.tokens(boss.org_uuid, uuid.UUID(accounts(boss, acme)["tiktok"]["id"]))
    assert world.live[now.access] == ("tiktok", "acme")


def test_deleting_the_agency_deletes_the_secrets(world, agency, db):
    boss = agency()
    connect(boss, client(boss, "Acme"), "meta", "acme")
    sql(db, "DELETE FROM clients")
    assert sql(db, "SELECT count(*) FROM credentials") == [(0,)]
