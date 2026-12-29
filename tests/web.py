"""Browsers, a mailbox and shortcuts for testing the hosted API from the outside."""
import base64
import email
import re
import uuid
from email import policy

import boto3
import pytest
from fastapi.testclient import TestClient
from moto.server import ThreadedMotoServer
from sqlalchemy import text

from app.config import get_settings
from app.engine import context


SITE = "https://app.clipforge.test"
PW, PW2 = "correct horse battery", "another long password"


@pytest.fixture
def outbox(tmp_path):
    return tmp_path / "outbox"


@pytest.fixture
def api(db, outbox, monkeypatch):
    for k, v in {"PUBLIC_URL": SITE, "MAIL_URL": f"file://{outbox}", "MAIL_FROM": "ClipForge <no-reply@clipforge.test>",
                 "PASSWORD_BREACH_CHECK": "0",
                 "CREDENTIAL_KEYS": f"k1:{base64.b64encode(b'1' * 32).decode()}"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(context, "_required", False)  # create_app sets it; put it back for the other tests
    get_settings.cache_clear()
    from app.hosted import create_app

    return create_app()


@pytest.fixture
def browser(api):
    """Makes separate browsers: each has its own cookies."""
    def new(ip="203.0.113.1"):
        return TestClient(api, base_url=SITE, headers={"Origin": SITE}, client=(ip, 5000), raise_server_exceptions=False)
    return new


def post(c, path, **body):
    return c.post(f"/api/v1{path}", json=body)


def mails(outbox):
    files = sorted(outbox.glob("*.eml"), key=lambda p: p.stat().st_mtime_ns) if outbox.exists() else []
    return [email.message_from_bytes(f.read_bytes(), policy=policy.default) for f in files]


def newest_token(outbox):
    return re.search(r"#token=(\S+)", mails(outbox)[-1].get_content())[1]


def join(c, outbox, address="asha@example.com", password=PW):
    """Register, open the emailed link, and stay signed in."""
    assert post(c, "/auth/register", email=address, name="Asha", password=password, accept_terms=True).status_code == 202
    r = post(c, "/auth/verify-email", token=newest_token(outbox), password=password)
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return r


def code(r):
    return r.status_code, r.json()["error"]["code"]


def sql(db, query, **params):
    with db.owner.begin() as c:
        r = c.execute(text(query), params)
        return r.all() if r.returns_rows else None


@pytest.fixture(scope="session")
def s3_server():
    """A storage server on this computer."""
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture
def storage(s3_server, monkeypatch):
    bucket = f"test-{uuid.uuid4().hex[:12]}"
    s3 = boto3.client("s3", endpoint_url=s3_server, region_name="us-east-1", aws_access_key_id="test",
                      aws_secret_access_key="testtest")
    s3.create_bucket(Bucket=bucket)
    for k, v in {"ENDPOINT": s3_server, "REGION": "us-east-1", "BUCKET": bucket, "ACCESS_KEY": "test",
                 "SECRET_KEY": "testtest"}.items():
        monkeypatch.setenv(f"STORAGE_{k}", v)
    get_settings.cache_clear()
    return s3, bucket
