"""F-1: nobody sees a traceback, and every error can be found in the log by its reference."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.config import get_settings
from app.services import highlight_ai
from app.services import social_publisher as sp
from app.utils import errors
from app.utils.job_store import get_store
from app.utils.logs import JsonFormatter, TextFormatter, request_id
from app.utils.media import MediaError

H = {"X-API-Token": "test-token"}


def client(**kw):
    from app.main import app

    return TestClient(app, **kw)


def caught(exc):
    try:
        raise exc
    except type(exc) as e:
        return e


# ---------------------------------------------------------------- jobs
def failed_job(monkeypatch, tmp_path, exc):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")

    def boom(*a, **k):
        raise exc
    monkeypatch.setattr(highlight_ai, "find_highlights", boom)
    return pipeline.submit("upload", "v.mp4", raw_path=video)


def test_failed_job_shows_a_reference_and_the_log_has_the_traceback(monkeypatch, tmp_path, caplog):
    job = failed_job(monkeypatch, tmp_path, KeyError("/Users/amit/secret/path"))
    j = client().get(f"/jobs/{job}", headers=H).json()
    ref = j["meta"]["error_ref"]
    assert j["status"] == "failed" and j["meta"]["error_code"] == "internal_error" and ref in j["error"]
    everything = json.dumps(j)
    assert "Traceback" not in everything and "secret/path" not in everything and "KeyError" not in everything
    rec = next(r for r in caplog.records if getattr(r, "error_ref", None) == ref)
    assert rec.exc_info and rec.job_id == job


def test_ffmpeg_output_is_not_shown(monkeypatch, tmp_path):
    job = failed_job(monkeypatch, tmp_path, MediaError("ffmpeg failed (1): /srv/data/raw/x.mp4: Invalid data"))
    j = get_store().get(job)
    assert j["meta"]["error_code"] == "media_failed" and "/srv" not in j["error"]


def test_tracebacks_stored_by_older_versions_are_hidden():
    store = get_store()
    old = "it broke\nTraceback (most recent call last):\n  File \"/x.py\", line 1\nValueError: it broke"
    src = store.create("source", status="failed", error=old)
    store.create("clip", status="failed", parent_id=src, error=old)
    for body in (client().get(f"/jobs/{src}", headers=H).json(), client().get("/api/jobs", headers=H).json()[0]):
        assert body["error"] == "it broke" and body["clips"][0]["error"] == "it broke"


@pytest.mark.parametrize("exc,code,shown", [
    (sp.PublishError("YouTube daily upload quota reached"), "publish_failed", "quota"),
    (MediaError("a.mp4 has no video stream"), "no_video", "no video"),
    (MediaError("ffmpeg timed out after 5s"), "media_timeout", "too long"),
    (FileNotFoundError("/home/x/raw.mp4"), "file_missing", "missing"),
    (ZeroDivisionError("division by zero"), "internal_error", "inside ClipForge"),
    (RuntimeError("from some library"), "internal_error", "inside ClipForge"),
])
def test_public_messages(exc, code, shown):
    err = errors.public_error(caught(exc))
    assert err.code == code and shown in err.message
    assert "/home" not in err.message and "library" not in err.message


def test_messages_written_by_the_app_are_kept_and_tokens_masked():
    with pytest.raises(RuntimeError) as e:
        sp.instagram_token()
    assert "INSTAGRAM_ACCESS_TOKEN is not set" in errors.public_error(e.value).message
    assert "s3cret" not in errors.public_error(sp.PublishError("x?access_token=s3cret")).message


# ---------------------------------------------------------------- web answers
def test_unexpected_error_in_a_request(monkeypatch, caplog):
    monkeypatch.setattr(pipeline, "refresh_stats", lambda: 1 / 0)
    r = client().post("/api/stats/refresh", headers=H)
    rid = r.headers["x-request-id"]
    assert r.status_code == 500 and rid in r.json()["detail"]
    assert r.json()["error"] == {"code": "internal_error", "message": r.json()["detail"], "request_id": rid}
    assert "division" not in r.text and "content-security-policy" in r.headers
    assert any(x.exc_info for x in caplog.records)
    assert request_id.get() is None


def test_errors_have_codes_and_keep_the_old_field():
    c = client()
    r = c.get("/jobs/nope", headers=H)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found" and "detail" in r.json()
    assert c.get("/api/jobs").json()["error"]["code"] == "not_signed_in"


def test_invalid_values_are_not_echoed():
    r = client().post("/api/publishing/facebook", headers=H, json={"page_token": "s3cret-token"})
    assert r.status_code == 422 and "s3cret" not in r.text
    assert r.json()["error"]["code"] == "invalid" and "page_id" in r.json()["error"]["fields"]


# ---------------------------------------------------------------- logs
def record(msg, **extra):
    try:
        raise RuntimeError("https://x.example/?access_token=s3cret")
    except RuntimeError as e:
        rec = logging.LogRecord("app", logging.ERROR, "", 0, msg, (), (type(e), e, e.__traceback__))
    rec.__dict__.update(extra)
    return rec


def test_json_logs_are_one_line_with_ids_and_no_secrets():
    reset = request_id.set("req1")
    line = JsonFormatter().format(record("failed\nbadly ?token=s3cret", job_id="j1", error_ref="r1"))
    request_id.reset(reset)
    d = json.loads(line)
    assert "\n" not in line and "s3cret" not in line
    assert (d["level"], d["request_id"], d["job_id"], d["error_ref"]) == ("ERROR", "req1", "j1", "r1")
    assert "RuntimeError" in d["exception"]


def test_text_logs_mask_secrets_in_tracebacks():
    assert "s3cret" not in TextFormatter().format(record("x"))


def test_log_format_setting(monkeypatch):
    monkeypatch.setenv("LOG_FORMAT", "json")
    get_settings.cache_clear()
    assert get_settings().log_format == "json"
