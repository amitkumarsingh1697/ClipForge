"""How the hosted edition serves its pages. What the pages do is tested in web/e2e, in a real browser."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.web_app import add_pages
from pg import database, db  # noqa: F401
from web import SITE, api, browser, outbox, s3_server, storage  # noqa: F401


@pytest.fixture
def dist(tmp_path):
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<div id=root></div>")
    (root / "assets" / "a-123.js").write_text("1")
    (tmp_path / "secret.txt").write_text("secret")
    return root


@pytest.fixture
def pages(dist, storage, db, outbox, monkeypatch):  # noqa: F811
    """The whole app, with this build in place of the real one."""
    from app import hosted

    monkeypatch.setattr(hosted, "add_pages", lambda app: add_pages(app, dist))
    from app.config import get_settings
    from app.engine import context
    for k, v in {"PUBLIC_URL": SITE, "CREDENTIAL_KEYS": ""}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(context, "_required", False)
    get_settings.cache_clear()
    return TestClient(hosted.create_app(), base_url=SITE)


def test_every_address_that_is_not_a_file_is_the_app(pages):
    for path in ("/", "/sign-in", "/w/some-agency/team"):
        r = pages.get(path)
        assert r.status_code == 200 and "id=root" in r.text
        assert r.headers["cache-control"] == "no-cache"  # so that people get a new version at once


def test_a_stranger_sees_the_public_page_first(pages, dist):
    (dist / "site.html").write_text("<p>public</p>")
    for path in ("/", "/home", "/terms", "/privacy"):
        assert "public" in pages.get(path).text
    r = pages.get("/", headers={"Cookie": "__Host-clipforge=x"})
    assert "id=root" in r.text and r.headers["vary"] == "Cookie"
    assert "id=root" in pages.get("/sign-in").text


def test_files_and_what_is_not_there(pages):
    r = pages.get("/assets/a-123.js")
    assert r.text == "1" and "immutable" in r.headers["cache-control"]
    assert pages.get("/assets/old-999.js").status_code == 404
    r = pages.get("/api/v1/nothing")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert pages.get("/api/v1/me").status_code == 401
    assert pages.post("/sign-in", headers={"Origin": SITE}).status_code == 405


@pytest.mark.parametrize("path", ["/../secret.txt", "/%2e%2e/secret.txt", "/assets/%2e%2e/%2e%2e/secret.txt",
                                  "/..%2fsecret.txt", "//etc/passwd", "/%00"])
def test_nothing_outside_the_build_is_served(pages, path):
    r = pages.get(path)
    assert "secret" not in r.text and "root:" not in r.text


def test_the_pages_policy(pages, storage):  # noqa: F811
    policy = dict(p.split(" ", 1) for p in pages.get("/").headers["content-security-policy"].split("; "))
    assert policy["default-src"] == "'none'" and policy["script-src"] == "'self'" and policy["style-src"] == "'self'"
    assert policy["frame-ancestors"] == "'none'" and policy["base-uri"] == "'none'"
    where = storage[0].meta.endpoint_url
    assert where in policy["connect-src"] and where in policy["media-src"] and where in policy["img-src"]
    assert pages.get("/api/v1/me").headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert pages.get("/api/v1/me").headers["cache-control"] == "no-store"


def test_without_a_build_only_the_api_is_served(tmp_path):
    app = FastAPI()
    add_pages(app, tmp_path)
    assert TestClient(app).get("/").status_code == 404
