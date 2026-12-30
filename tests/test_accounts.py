"""F-3: accounts through the real API, on a real database, with emails written to a folder."""
import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from pg import database, db  # noqa: F401
from web import PW, PW2, SITE, api, browser, code, join, mails, newest_token, outbox, post, sql  # noqa: F401

import httpx

from app.config import get_settings
from app.core import mail, passwords, rate_limit
from app.core.web_app import COOKIE
from app.modules.identity import service

# ---------------------------------------------------------------- register and confirm
def test_register_confirm_and_use(browser, outbox, db):
    c = browser()
    r = post(c, "/auth/register", email="Asha@Example.com", name=" Asha ", password=PW, accept_terms=True)
    assert r.status_code == 202 and COOKIE not in c.cookies
    token = newest_token(outbox)
    assert mails(outbox)[0]["To"].lower() == "asha@example.com" and f"{SITE}/verify-email#token=" in mails(outbox)[0].get_content()
    r = post(c, "/auth/verify-email", token=token, password=PW)
    assert r.json()["user"]["name"] == "Asha"
    cookie = r.headers["set-cookie"]
    assert all(x in cookie for x in ("__Host-", "HttpOnly", "Secure", "SameSite=lax", "Path=/")) and "Domain" not in cookie
    assert c.get("/api/v1/me").json()["user"]["email"].lower() == "asha@example.com"
    assert code(post(browser(), "/auth/verify-email", token=token, password=PW)) == (400, "link_expired")  # once only

    # Neither the password, the cookie nor the link can be read from the database
    dump = str(sql(db, "SELECT * FROM users")) + str(sql(db, "SELECT * FROM sessions")) + str(sql(db, "SELECT * FROM user_tokens"))
    assert PW not in dump and c.cookies[COOKIE] not in dump and token not in dump and "$argon2id$" in dump


def test_an_email_in_other_case_is_the_same_account(browser, outbox, db):
    join(browser(), outbox)
    assert post(browser(), "/auth/login", email="ASHA@EXAMPLE.COM", password=PW).status_code == 200
    post(browser(), "/auth/register", email="ASHA@example.com", name="x", password=PW2, accept_terms=True)
    assert sql(db, "SELECT count(*) FROM users") == [(1,)]


def test_cannot_sign_in_before_confirming(browser, outbox):
    c = browser()
    post(c, "/auth/register", email="asha@example.com", name="Asha", password=PW, accept_terms=True)
    first = newest_token(outbox)
    assert code(post(c, "/auth/login", email="asha@example.com", password=PW)) == (403, "email_not_confirmed")
    assert COOKIE not in c.cookies and len(mails(outbox)) == 2  # it sent a new link, and only the new one works
    assert code(post(c, "/auth/verify-email", token=first, password=PW)) == (400, "link_expired")
    assert post(c, "/auth/verify-email", token=newest_token(outbox), password=PW).status_code == 200


def test_a_stranger_cannot_prepare_an_account_for_someone(browser, outbox):
    """The stranger registers the address, and the owner clicks the link that arrives."""
    post(browser(), "/auth/register", email="asha@example.com", name="Asha", password="the stranger's password", accept_terms=True)
    owner = browser()
    assert code(post(owner, "/auth/verify-email", token=newest_token(outbox), password=PW)) == (400, "wrong_password")
    # The owner registers, which replaces the stranger's password
    join(owner, outbox)
    assert code(post(browser(), "/auth/login", email="asha@example.com", password="the stranger's password")) \
        == (401, "wrong_login")


def test_answers_do_not_reveal_who_has_an_account(browser, outbox):
    join(browser(), outbox)
    c = browser("203.0.113.9")

    def same(path, **body):
        known, unknown = (post(c, path, email=e, **body) for e in ("asha@example.com", "nobody@example.com"))
        strip = lambda r: {**r.json(), "error": {**r.json().get("error", {}), "request_id": ""}}  # noqa: E731
        assert (known.status_code, strip(known)) == (unknown.status_code, strip(unknown)), path

    same("/auth/login", password="wrong password here")
    same("/auth/password/forgot")
    same("/auth/register", name="x", password=PW2, accept_terms=True)
    assert "already have" in [m for m in mails(outbox) if m["To"] == "asha@example.com"][-1]["Subject"]
    assert post(c, "/auth/login", email="asha@example.com", password=PW).status_code == 200  # nothing changed


def test_unknown_emails_still_cost_a_password_check(browser, monkeypatch):
    checked = []
    real = passwords._hasher.verify
    monkeypatch.setattr(passwords, "_hasher", type("H", (), {"verify": lambda _, h, p: checked.append(h) or real(h, p)})())
    post(browser(), "/auth/login", email="nobody@example.com", password=PW)
    assert checked == [passwords._NOBODY]


# ---------------------------------------------------------------- passwords
@pytest.mark.parametrize("bad", ["short", "a" * 20, "asha.long.name", "x1y2z" * 60])
def test_weak_passwords(browser, outbox, bad):
    r = post(browser(), "/auth/register", email="asha.long.name@example.com", name="A", password=bad, accept_terms=True)
    assert code(r) == (422, "weak_password") and r.json()["error"]["fields"]["password"] and not mails(outbox)


def test_leaked_passwords_are_refused_and_only_a_prefix_is_sent(api, monkeypatch):
    monkeypatch.setenv("PASSWORD_BREACH_CHECK", "1")
    get_settings.cache_clear()
    digest = hashlib.sha1(PW.encode()).hexdigest().upper()
    sent, answer = [], {"text": f"{digest[5:]}:42\r\n"}

    def get(url, **kw):
        sent.append((url, kw))
        return httpx.Response(200, request=httpx.Request("GET", url), **answer)
    monkeypatch.setattr(passwords.httpx, "get", get)
    with pytest.raises(passwords.ApiError, match="data leak"):
        passwords.check_new_password(PW, "a@example.com")
    assert sent[0][0].endswith(f"/range/{digest[:5]}") and digest[5:] not in str(sent)
    answer["text"] = f"{digest[5:]}:0"  # padding, not a real match
    passwords.check_new_password(PW, "a@example.com")

    def down(url, **kw):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(passwords.httpx, "get", down)
    passwords.check_new_password(PW, "a@example.com")


def test_invalid_input_does_not_echo_the_password(browser):
    r = post(browser(), "/auth/register", email="not an email", name="A", password=PW, accept_terms=True)
    assert code(r) == (422, "invalid") and "email" in r.json()["error"]["fields"] and PW not in r.text
    assert code(post(browser(), "/auth/login", email="a@example.com", password=PW, admin=True)) == (422, "invalid")


def test_reset_signs_out_everywhere_and_works_once(browser, outbox):
    old = browser()
    join(old, outbox)
    c = browser()
    post(c, "/auth/password/forgot", email="asha@example.com")
    stale = newest_token(outbox)
    post(c, "/auth/password/forgot", email="asha@example.com")
    token = newest_token(outbox)
    assert code(post(c, "/auth/password/reset", token=stale, password=PW2)) == (400, "link_expired")
    assert code(post(c, "/auth/password/reset", token=token, password="short")) == (422, "weak_password")  # link survives
    assert post(c, "/auth/password/reset", token=token, password=PW2).status_code == 200
    assert "was changed" in mails(outbox)[-1]["Subject"]
    assert code(post(c, "/auth/password/reset", token=token, password=PW)) == (400, "link_expired")
    assert code(old.get("/api/v1/me")) == (401, "not_signed_in")
    assert code(post(c, "/auth/login", email="asha@example.com", password=PW)) == (401, "wrong_login")
    assert post(c, "/auth/login", email="asha@example.com", password=PW2).status_code == 200


def test_links_expire_and_fit_one_purpose(browser, outbox, db):
    c = browser()
    post(c, "/auth/register", email="asha@example.com", name="A", password=PW, accept_terms=True)
    token = newest_token(outbox)
    assert code(post(c, "/auth/password/reset", token=token, password=PW2)) == (400, "link_expired")
    sql(db, "UPDATE user_tokens SET expires_at = now() - interval '1 second'")
    assert code(post(c, "/auth/verify-email", token=token, password=PW)) == (400, "link_expired")


def test_a_link_used_twice_at_once_works_once(browser, outbox):
    c = browser()
    post(c, "/auth/register", email="asha@example.com", name="A", password=PW, accept_terms=True)
    token, gate = newest_token(outbox), threading.Barrier(4)

    def use(_):
        b = browser()
        gate.wait()
        return post(b, "/auth/verify-email", token=token, password=PW).status_code
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(use, range(4))) == [200, 400, 400, 400]


def test_change_password(browser, outbox):
    here, there = browser(), browser()
    join(here, outbox)
    there_csrf = post(there, "/auth/login", email="asha@example.com", password=PW).json()["csrf_token"]
    before = here.cookies[COOKIE]
    assert code(post(here, "/me/password", current_password="not this one", new_password=PW2)) == (400, "wrong_password")
    r = post(here, "/me/password", current_password=PW, new_password=PW2)
    assert r.status_code == 200 and here.cookies[COOKIE] != before
    assert here.get("/api/v1/me").status_code == 200
    there.headers["X-CSRF-Token"] = there_csrf
    assert there.get("/api/v1/me").status_code == 401
    copied = browser()
    copied.cookies.set(COOKIE, before)
    assert copied.get("/api/v1/me").status_code == 401  # a copy of the old cookie is dead too


# ---------------------------------------------------------------- sessions
def test_sign_out_and_session_list(browser, outbox):
    a, b = browser("203.0.113.1"), browser("203.0.113.2")
    join(a, outbox)
    b.headers["X-CSRF-Token"] = post(b, "/auth/login", email="asha@example.com", password=PW).json()["csrf_token"]
    items = a.get("/api/v1/me/sessions").json()["items"]
    assert {i["ip"] for i in items} == {"203.0.113.1", "203.0.113.2"} and sum(i["current"] for i in items) == 1
    other = next(i["id"] for i in items if not i["current"])
    assert a.delete(f"/api/v1/me/sessions/{other}").status_code == 204
    assert b.get("/api/v1/me").status_code == 401 and a.get("/api/v1/me").status_code == 200
    cookie = a.cookies[COOKIE]
    assert post(a, "/auth/logout").status_code == 204 and COOKIE not in a.cookies
    a.cookies.set(COOKIE, cookie)
    assert a.get("/api/v1/me").status_code == 401  # ended on the server, not just forgotten by the browser


def test_sign_out_everywhere_else(browser, outbox):
    a, b = browser(), browser()
    join(a, outbox)
    post(b, "/auth/login", email="asha@example.com", password=PW)
    assert a.delete("/api/v1/me/sessions").status_code == 204
    assert (a.get("/api/v1/me").status_code, b.get("/api/v1/me").status_code) == (200, 401)


def test_nobody_can_end_someone_elses_session(browser, outbox):
    a, b = browser(), browser()
    join(a, outbox)
    join(b, outbox, "ben@example.com")
    mine = a.get("/api/v1/me/sessions").json()["items"][0]["id"]
    assert code(b.delete(f"/api/v1/me/sessions/{mine}")) == (404, "not_found")
    assert a.get("/api/v1/me").status_code == 200


@pytest.mark.parametrize("change", ["expires_at = now()", "last_seen_at = now() - interval '8 days'", "revoked_at = now()"])
def test_sessions_end(browser, outbox, db, change):
    c = browser()
    join(c, outbox)
    sql(db, f"UPDATE sessions SET {change}")
    assert code(c.get("/api/v1/me")) == (401, "not_signed_in")


def test_a_disabled_account_is_out_at_once(browser, outbox, db):
    c = browser()
    join(c, outbox)
    sql(db, "UPDATE users SET disabled_at = now()")
    assert c.get("/api/v1/me").status_code == 401
    assert code(post(browser(), "/auth/login", email="asha@example.com", password=PW)) == (401, "wrong_login")


# ---------------------------------------------------------------- other websites
def test_requests_from_other_sites_are_refused(browser, outbox):
    c = browser()
    csrf = join(c, outbox).json()["csrf_token"]
    del c.headers["X-CSRF-Token"]
    assert code(post(c, "/auth/logout")) == (403, "csrf")
    c.headers["X-CSRF-Token"] = "0" * 64
    assert code(post(c, "/auth/logout")) == (403, "csrf")
    assert code(c.post("/api/v1/auth/logout", headers=[(b"X-CSRF-Token", "é".encode())])) == (403, "csrf")
    c.headers["X-CSRF-Token"] = csrf
    for origin in ("https://evil.test", "null", f"{SITE}.evil.test", "http://app.clipforge.test"):
        assert code(c.post("/api/v1/auth/logout", headers={"Origin": origin})) == (403, "forbidden")
        assert code(c.post("/api/v1/auth/login", headers={"Origin": origin}, json={})) == (403, "forbidden")
    del c.headers["Origin"]
    assert code(post(c, "/auth/logout")) == (403, "forbidden")
    assert code(c.get("/api/v1/me", headers={"Host": "evil.test"})) == (400, "bad_request")
    assert c.get("/health", headers={"Host": "10.0.0.7"}).json() == {"status": "ok"}
    assert c.get("/api/v1/me").status_code == 200


def test_answers_are_never_cached(browser, outbox):
    c = browser()
    join(c, outbox)
    h = c.get("/api/v1/me").headers
    assert h["cache-control"] == "no-store" and h["strict-transport-security"] and h["x-request-id"]


# ---------------------------------------------------------------- too many attempts
def test_password_guessing_is_limited_per_address(browser, outbox):
    join(browser(), outbox)
    bad, good = browser("198.51.100.1"), browser("198.51.100.2")
    got = [post(bad, "/auth/login", email="asha@example.com", password=f"wrong guess {i}").status_code for i in range(11)]
    assert got == [401] * 10 + [429]
    r = post(bad, "/auth/login", email="asha@example.com", password=PW)
    assert code(r) == (429, "rate_limited") and 0 < int(r.headers["retry-after"]) <= 900
    assert post(good, "/auth/login", email="asha@example.com", password=PW).status_code == 200  # the owner still gets in


def test_nobody_can_flood_a_mailbox(browser, outbox):
    codes = [post(browser(f"198.51.100.{i}"), "/auth/password/forgot", email="asha@example.com").status_code for i in range(6)]
    assert codes == [202] * 5 + [429]


def test_limits_count_exactly_and_start_again(db):
    def one(_):
        try:
            rate_limit.hit("t", "x", 10, 60)
            return True
        except rate_limit.ApiError:
            return False
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(one, range(30))) == 10
    sql(db, "UPDATE rate_limits SET expires_at = now() - interval '1 second'")
    assert one(0)
    rate_limit.hit("t", "y", 1, 60)
    assert sql(db, "SELECT count(*) FROM rate_limits") == [(2,)]


def test_an_ipv6_customer_is_one_address():
    assert rate_limit.network("2001:db8::1") == rate_limit.network("2001:db8::ffff") != rate_limit.network("2001:db8:0:1::1")
    assert rate_limit.network("::ffff:203.0.113.1") == rate_limit.network("203.0.113.1")


# ---------------------------------------------------------------- setup
def test_without_email_set_up_it_says_so(browser, monkeypatch):
    monkeypatch.delenv("MAIL_URL")
    get_settings.cache_clear()
    assert code(post(browser(), "/auth/register", email="a@example.com", name="A", password=PW, accept_terms=True)) == (503, "not_configured")
    assert code(post(browser(), "/auth/password/forgot", email="a@example.com")) == (503, "not_configured")


@pytest.mark.parametrize("url", ["", "http://app.example.com", "app.example.com", "ftp://localhost"])
def test_refuses_to_start_without_a_secure_address(db, monkeypatch, url):
    from app.core.http_security import ApiSecurity

    monkeypatch.setenv("PUBLIC_URL", url)
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="PUBLIC_URL"):
        ApiSecurity(None)


@pytest.mark.parametrize("scheme", ["smtps", "smtp+starttls"])
def test_smtp_uses_tls_before_the_password(monkeypatch, scheme):
    did = []

    class Server:
        def __init__(self, host, port, timeout, context=None):
            did.append(("connect", host, port, context is not None))
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, context): did.append(("starttls", context.check_hostname))
        def login(self, u, p): did.append(("login", u, p))
        def send_message(self, m): did.append(("send", m["To"], m["Subject"]))
    monkeypatch.setattr(mail.smtplib, "SMTP", Server)
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", Server)
    monkeypatch.setenv("MAIL_URL", f"{scheme}://user%40x:p%2Fw@mail.example.com")
    monkeypatch.setenv("MAIL_FROM", "ClipForge <no-reply@example.com>")
    get_settings.cache_clear()
    mail.send_mail("a@example.com", "Hi", "text")
    steps = [d[0] for d in did]
    assert steps == (["connect", "login", "send"] if scheme == "smtps" else ["connect", "starttls", "login", "send"])
    assert ("login", "user@x", "p/w") in did
    with pytest.raises(ValueError):  # no second header can be smuggled in
        mail.send_mail("a@example.com\nBcc: b@example.com", "Hi", "text")


def test_on_localhost_without_https_the_cookie_is_one_that_safari_keeps(api, browser, outbox, db, monkeypatch):
    from fastapi.testclient import TestClient

    from app.hosted import create_app

    here = "http://localhost:8190"
    monkeypatch.setenv("PUBLIC_URL", here)
    get_settings.cache_clear()
    c = TestClient(create_app(), base_url=here, headers={"Origin": here})
    r = join(c, outbox)
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("clipforge=") and "HttpOnly" in cookie and "Secure" not in cookie
    assert c.get("/api/v1/me").status_code == 200
    assert post(c, "/auth/logout").status_code == 204 and not c.cookies


def test_what_is_over_is_forgotten(browser, outbox, db):
    asha, never = browser(), "never@example.com"
    join(asha, outbox)
    other = browser()
    assert post(other, "/auth/login", email="asha@example.com", password=PW).status_code == 200
    post(browser(), "/auth/register", email=never, name="Somebody", password=PW, accept_terms=True)
    count = lambda t: sql(db, f"SELECT count(*) FROM {t}")[0][0]  # noqa: E731
    service.forget_old()
    assert (count("users"), count("sessions"), count("user_tokens")) == (2, 2, 2)  # nothing is old yet
    sql(db, "UPDATE users SET updated_at = now() - interval '8 days'")
    sql(db, "UPDATE user_tokens SET expires_at = now() - interval '1 minute'")
    sql(db, "UPDATE sessions SET last_seen_at = now() - interval '8 days' WHERE id = (SELECT id FROM sessions ORDER BY created_at LIMIT 1)")
    service.forget_old()
    assert sql(db, "SELECT email FROM users") == [("asha@example.com",)]
    assert (count("sessions"), count("user_tokens")) == (1, 0)
    assert other.get("/api/v1/me").status_code == 200 and asha.get("/api/v1/me").status_code == 401
