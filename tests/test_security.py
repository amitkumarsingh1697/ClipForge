"""Attacks reproduced in the security review. Each one worked before H-1."""
import json
import logging
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.utils import campaigns, runtime_settings
from app.utils.logs import RedactFilter, quiet_http_logs

H = {"X-API-Token": "test-token"}
EVIL = "https://evil.example"


def client(base_url="http://testserver", **kw):
    from app.main import app

    return TestClient(app, base_url=base_url, **kw)


@pytest.fixture
def no_token(monkeypatch):
    """The Mac default: no API_TOKEN, requests from this computer are trusted."""
    monkeypatch.setenv("API_TOKEN", "")
    get_settings.cache_clear()


# ---------------------------------------------------------------- S-01 other websites
@pytest.mark.parametrize("headers", [{"Origin": EVIL}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
                                     {"Origin": "http://testserver:3000"}, {"Sec-Fetch-Site": "same-site"}])
def test_other_sites_cannot_change_anything(no_token, headers):
    c = client()
    assert c.post("/api/stats/refresh", headers=headers).status_code == 403
    assert c.put("/api/settings", json={"watermark": "@evil"}, headers=headers).status_code == 403
    assert c.post("/upload", files={"file": ("a.mp4", b"x")}, headers=headers).status_code == 403
    assert runtime_settings.load()["watermark"] == ""
    assert not list(get_settings().raw_dir.iterdir())


@pytest.mark.parametrize("path", ["/api/jobs", "/api/settings", "/media/x.mp4", "/auth/youtube", "/jobs/x"])
def test_other_sites_cannot_open_api_links(no_token, path):
    assert client().get(path, headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"},
                        follow_redirects=False).status_code == 403


def test_a_link_to_the_app_and_googles_redirect_still_work():
    h = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
    assert client().get("/", headers=h).status_code == 200
    r = client().get("/auth/youtube/callback?state=none&code=1", headers=h)
    assert r.status_code == 400 and "expired" in r.text


@pytest.mark.parametrize("base,origin", [
    ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
    ("http://localhost:8000", "http://localhost:8000"),
    ("http://[::1]:8000", "http://[::1]:8000"),
    ("http://192.168.1.20:8000", "http://192.168.1.20:8000"),   # phone on the same Wi-Fi
    ("http://testserver", "https://testserver"),                # behind an HTTPS proxy
])
def test_the_app_itself_still_works_with_a_token(base, origin):
    c = client(base)
    same = {**H, "Origin": origin, "Sec-Fetch-Site": "same-origin"}
    assert c.put("/api/settings", json={"watermark": "@me"}, headers=same).status_code == 200
    assert c.get("/api/jobs", headers=same).status_code == 200
    assert c.get("/api/jobs", headers=H).status_code == 200                       # curl, scripts
    assert c.get("/api/jobs?token=test-token").status_code == 200                 # <video> tags
    assert c.get("/api/jobs", headers={**same, "X-API-Token": "no"}).status_code == 401


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "localhost.evil.example", "127.0.0.1.evil.example",
                                  "localhost@evil.example", "evil.example#localhost", ""])
def test_dns_rebinding_is_refused(no_token, host):
    for path in ("/", "/api/settings", "/health"):
        assert client().get(path, headers={"Host": host}).status_code == 400


def test_allowed_hosts_setting(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", "clip.example.ts.net, other.example")
    get_settings.cache_clear()
    assert client("http://clip.example.ts.net").get("/health").status_code == 200
    assert client("http://testserver").get("/health").status_code == 400


# ---------------------------------------------------------------- S-02 stored AI keys
@pytest.fixture
def listener():
    """A real server that records the credentials it is sent."""
    got = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            got.append(self.headers.get("x-api-key") or self.headers.get("authorization"))
            body = b'{"data": []}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", got
    srv.shutdown()
    srv.server_close()


@pytest.mark.parametrize("provider", ["claude", "chatgpt"])
def test_saved_key_is_not_sent_to_an_address_from_the_request(listener, provider):
    url, got = listener
    runtime_settings.save({"llm_provider": provider, "llm_model": "m", "llm_base_url": "", "llm_api_key": "sk-secret"})
    client().get("/api/llm/models", params={"provider": provider, "base_url": url}, headers=H)
    assert "sk-secret" not in str(got)


def test_key_goes_only_to_its_own_address(listener):
    url, got = listener
    save, key = runtime_settings.save, runtime_settings.api_key
    st = save({"llm_provider": "chatgpt", "llm_model": "m", "llm_base_url": url, "llm_api_key": "sk-proxy"})
    client().get("/api/llm/models", params={"provider": "chatgpt", "base_url": url}, headers=H)
    assert got == ["Bearer sk-proxy"]                                   # saved together: allowed
    assert key(st, "chatgpt", "https://api.openai.com/v1/") == "sk-proxy"
    for bad in ("https://api.openai.com.evil.example/v1", "http://api.openai.com/v1", "https://api.openai.com/x",
                "https://api.openai.com@evil.example/v1", "https://api.openai.com:444/v1", "http://[bad"):
        assert key(st, "chatgpt", bad) == ""
    st = save({"llm_base_url": "https://evil.example/v1"})              # changing only the address
    assert key(st) == "" and runtime_settings.public(st)["llm_api_key"] is False
    st = save({"llm_base_url": "https://api.openai.com/v1"})
    assert key(st) == "sk-proxy"


@pytest.mark.parametrize("old", [
    {"llm_provider": "chatgpt", "llm_base_url": "https://my-proxy.example/v1", "llm_keys": {"chatgpt": "k"}},
    {"llm_provider": "chatgpt", "llm_base_url": "https://my-proxy.example/v1", "llm_api_key": "k"},
])
def test_keys_saved_by_older_versions_keep_working(old):
    path = get_settings().data_dir / "settings.json"
    path.write_text(json.dumps(old))
    assert runtime_settings.api_key(runtime_settings.load()) == "k"
    st = runtime_settings.save({"llm_base_url": "https://evil.example/v1"})
    assert runtime_settings.api_key(st) == ""
    assert "llm_key_urls" not in runtime_settings.public(st)


# ---------------------------------------------------------------- S-03, S-11 script injection
def test_callback_escapes_its_parameters():
    r = client().get("/auth/youtube/callback", params={"error": "<script>alert(1)</script>"})
    assert "<script>" not in r.text and "&lt;script&gt;" in r.text


def test_callback_escapes_errors(monkeypatch):
    from app.utils import auth_helpers

    def boom(*a):
        raise RuntimeError("<img src=x onerror=alert(1)>")
    monkeypatch.setattr(auth_helpers, "youtube_finish", boom)
    assert "<img" not in client().get("/auth/youtube/callback?state=x").text


@pytest.mark.parametrize("field", ["url", "source_url"])
@pytest.mark.parametrize("link", ["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,x", "java\nscript:x",
                                  "javascript://x/%0aalert(1)", "https:///x"])
def test_campaign_links_must_be_web_links(field, link):
    r = client().post("/api/campaigns", json={"name": "x", field: link}, headers=H)
    if r.status_code == 200:  # kept only as an ordinary web address
        assert r.json()[field].startswith("https://")
    else:
        assert r.status_code == 422
        assert campaigns.load() == []


def test_campaign_links_ok_and_old_bad_ones_are_dropped():
    c = campaigns.upsert({"name": "a", "url": "whop.com/x", "source_url": "http://ok.example/a:b"})
    assert (c["url"], c["source_url"]) == ("https://whop.com/x", "http://ok.example/a:b")
    p = get_settings().data_dir / "campaigns.json"
    p.write_text(json.dumps([{"id": "1", "name": "old", "url": "javascript:alert(1)"}]))
    assert campaigns.load()[0]["url"] == ""


# ---------------------------------------------------------------- S-07, S-08, S-10, S-12, S-13
def test_security_headers_on_every_answer():
    c = client()
    for r in (c.get("/"), c.get("/api/jobs"), c.get("/health", headers={"Host": "evil.example"})):
        csp = r.headers["content-security-policy"]
        script = next(p for p in csp.split("; ") if p.startswith("script-src"))
        assert "'sha256-" in script and "unsafe-inline" not in script
        assert "frame-ancestors 'none'" in csp
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"


def test_api_description_is_not_public():
    assert [client().get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404] * 3


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_credentials_are_private_to_this_user():
    from app.utils import auth_helpers

    path = get_settings().data_dir / "settings.json"
    path.write_text("{}")
    path.chmod(0o644)
    runtime_settings.load()
    assert _mode(path) == 0o600  # written by an older version
    path.unlink()
    runtime_settings.save({"llm_provider": "claude", "llm_model": "m", "llm_api_key": "k"})
    assert _mode(path) == 0o600
    auth_helpers.save_instagram("1", "t", "a", "s")
    auth_helpers.save_facebook("1", "t")
    auth_helpers.save_tiktok("k", "s", "t")
    files = list(get_settings().secrets_dir.iterdir())
    assert len(files) == 4 and all(_mode(f) == 0o600 for f in files)


def test_first_use_of_the_instagram_token_from_env_is_saved_private(monkeypatch):
    from app.utils import auth_helpers

    monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "tok")
    get_settings.cache_clear()
    assert auth_helpers.instagram_token() == "tok"
    assert _mode(get_settings().secrets_dir / "instagram_token.json") == 0o600


def test_access_log_masks_tokens():
    from uvicorn.logging import AccessFormatter

    quiet_http_logs()
    assert any(isinstance(f, RedactFilter) for f in logging.getLogger("uvicorn.access").filters)
    for url in ("/media/a.mp4?token=s3cret&v=1", "/auth/youtube/callback?state=a&code=s3cret"):
        rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                                ("127.0.0.1:1", "GET", url, "1.1", 200), None)
        assert RedactFilter().filter(rec)
        line = AccessFormatter("%(client_addr)s %(request_line)s %(status_code)s", use_colors=False).format(rec)
        assert "s3cret" not in line and "***" in line and "200" in line


def test_jobs_limit_has_a_ceiling():
    assert client().get("/api/jobs?limit=200", headers=H).status_code == 200
    for bad in (201, 0, -1):
        assert client().get(f"/api/jobs?limit={bad}", headers=H).status_code == 422


def test_docker_port_is_not_open_to_the_network():
    from pathlib import Path

    text = (Path(__file__).parents[1] / "docker-compose.yml").read_text()
    assert '"${CLIPFORGE_BIND:-127.0.0.1}:8000:8000"' in text and '"8000:8000"' not in text


def test_httpx_does_not_follow_redirects_with_a_key():
    """The key must not travel on if the provider's address answers with a redirect."""
    from app.services import llm

    seen = []

    def handler(req):
        seen.append(req.url.host)
        return httpx.Response(302, headers={"Location": "https://evil.example/"})
    with pytest.raises(llm.LLMError):
        llm.list_models("claude", "", "k", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen == ["api.anthropic.com"]
