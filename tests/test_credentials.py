"""F-6: stored secrets are encrypted, bound to their place, and survive a change of the master key."""
import base64
import json
import logging

import pytest
from pg import database, db  # noqa: F401
from test_workspaces import agency, person  # noqa: F401
from web import api, browser, code, outbox, sql  # noqa: F401

import httpx

from app.config import get_settings
from app.core import crypto
from app.core.tenancy import tenant_session, workspaces_from
from app.modules.ai_gateway import service as ai
from app.modules.all_models import Credential
from app.modules.credentials import service as credentials
from app.services import llm

KEY = "sk-ant-very-secret-value-9876"
K1, K2 = (f"{n}:{base64.b64encode(c * 32).decode()}" for n, c in (("k1", b"1"), ("k2", b"2")))


@pytest.fixture
def use_keys(monkeypatch):
    def use(value):
        monkeypatch.setenv("CREDENTIAL_KEYS", value)
        get_settings.cache_clear()
    return use


@pytest.fixture
def provider(monkeypatch):
    """The providers' servers. Records what is sent, and accepts only KEY."""
    seen, state = [], {"down": False}

    def answer(request):
        seen.append(request)
        if state["down"]:
            raise httpx.ConnectError("down")
        sent = request.headers.get("x-api-key") or request.headers.get("authorization", "").removeprefix("Bearer ")
        if sent != KEY and not (request.url.host == "openrouter.ai" and request.url.path.endswith("/models")):
            return httpx.Response(401, json={"error": f"bad key {sent}"})
        return httpx.Response(200, json={"data": [{"id": "model-1"}]})
    real = httpx.Client
    monkeypatch.setattr(llm.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    monkeypatch.setattr(ai.httpx, "get", lambda url, **kw: llm.httpx.Client().get(url, **kw))
    return type("P", (), {"seen": seen, "state": state})


def test_a_key_is_saved_encrypted_and_never_shown(agency, provider, db, caplog):
    boss = agency()
    with caplog.at_level(logging.DEBUG):
        r = boss("PUT", "/ai/providers/claude/key", key=KEY)
        assert r.status_code == 200 and r.json()["key"]["hint"] == "9876"
        assert boss.get("/ai/providers/claude/models")["items"] == ["model-1"]  # the stored key works
        shown = json.dumps(boss.get("/ai/providers")) + json.dumps(boss.get("/audit-events"))
    assert {str(x.url) for x in provider.seen} == {"https://api.anthropic.com/v1/models?limit=100"}
    dump = str(sql(db, "SELECT c::text, encode(ciphertext, 'escape'), encode(wrapped_key, 'escape') FROM credentials c"))
    for place in (shown, dump, caplog.text, r.text):
        assert KEY not in place and "very-secret" not in place
    assert "ai_key.saved" in shown
    boss.ok("PUT", "/ai/providers/claude/key", key=KEY)
    assert sql(db, "SELECT count(*) FROM credentials") == [(1,)]  # replaced, not added
    boss.ok("DELETE", "/ai/providers/claude/key")
    assert sql(db, "SELECT count(*) FROM credentials") == [(0,)]
    assert code(boss("GET", "/ai/providers/claude/models")) == (409, "wrong_state")


def test_bad_keys_and_providers(agency, provider, db):
    boss = agency()
    for name in ("claude", "chatgpt", "openrouter"):
        r = boss("PUT", f"/ai/providers/{name}/key", key="sk-this-one-is-wrong")
        assert code(r) == (422, "key_refused") and "this-one" not in r.text, name
    for name in ("ollama", "lmstudio", "openai", "none", "nope"):  # local servers and unknown names
        assert code(boss("PUT", f"/ai/providers/{name}/key", key=KEY)) == (404, "not_found")
    r = boss("PUT", "/ai/providers/claude/key", key=KEY, base_url="http://169.254.169.254")
    assert code(r) == (422, "invalid") and KEY not in r.text
    r = boss("PUT", "/ai/providers/claude/key", key="has a\nnewline in it")
    assert code(r) == (422, "invalid")
    provider.state["down"] = True
    assert code(boss("PUT", "/ai/providers/claude/key", key=KEY)) == (502, "upstream_failed")
    assert sql(db, "SELECT count(*) FROM credentials") == [(0,)]
    assert all(p["url"].startswith("https://") for p in ai.PROVIDERS.values())


def test_a_secret_only_opens_where_it_belongs(agency, use_keys, db):
    a, b = agency("nova"), agency("rival")
    with tenant_session(a.org_uuid) as s:
        c = credentials.add(s, "social", "youtube", "token")
        s.expunge(c)
    assert credentials.reveal(c) == "token"
    for field, value in (("org_id", b.org_uuid), ("provider", "tiktok"), ("purpose", "ai"),
                         ("ciphertext", c.ciphertext[:-1] + bytes([c.ciphertext[-1] ^ 1]))):
        before = getattr(c, field)
        setattr(c, field, value)
        with pytest.raises(crypto.CannotDecrypt):
            credentials.reveal(c)
        setattr(c, field, before)


def test_changing_the_master_key(agency, use_keys, db):
    orgs = [agency("nova").org_uuid, agency("rival").org_uuid]
    for org in orgs:
        with tenant_session(org) as s:
            credentials.add(s, "social", "youtube", f"token of {org}")
    before = sql(db, "SELECT id, ciphertext FROM credentials ORDER BY id")

    use_keys(f"{K2},{K1}")
    assert credentials.rotate() == (2, 0) and credentials.rotate() == (0, 0)
    use_keys(K2)  # the old key is gone
    for org in orgs:
        with tenant_session(org) as s:
            c = s.query(Credential).one()
            assert c.kek_id == "k2" and credentials.reveal(c) == f"token of {org}"
    assert sql(db, "SELECT id, ciphertext FROM credentials ORDER BY id") == before  # only the small keys changed

    use_keys(K1)  # someone removed the wrong one: nothing is lost, and it says so
    assert credentials.rotate() == (0, 2)
    with tenant_session(orgs[0]) as s, pytest.raises(crypto.CannotDecrypt, match="k2"):
        credentials.reveal(s.query(Credential).one())


def test_the_system_function_gives_ids_only(agency, db):
    a = agency()
    with tenant_session(a.org_uuid) as s:
        credentials.add(s, "social", "youtube", "x")
    assert workspaces_from("system_orgs_with_old_keys", "other") == [a.org_uuid]
    for bad in ("pg_sleep", "system_orgs_x(); DROP TABLE users; --"):
        with pytest.raises(ValueError):
            workspaces_from(bad)


@pytest.mark.parametrize("bad", ["k1", "k1:short", "k1:!!!", f"{K1},{K1}", f"bad id:{K1[3:]}"])
def test_malformed_master_keys_stop_the_start(use_keys, bad):
    use_keys(bad)
    with pytest.raises(RuntimeError, match="CREDENTIAL_KEYS") as e:
        crypto.master_keys()
    assert K1[3:] not in str(e.value)


def test_without_a_master_key_nothing_is_stored(agency, provider, use_keys, db):
    boss = agency()
    use_keys("")
    assert code(boss("PUT", "/ai/providers/claude/key", key=KEY)) == (503, "not_configured")
    assert sql(db, "SELECT count(*) FROM credentials") == [(0,)]
