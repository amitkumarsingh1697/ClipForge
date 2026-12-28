"""One test per bug from docs/PRODUCT_AUDIT.md fixed in H-2. Each failed before its fix."""
import json
import sqlite3
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.config import get_settings
from app.services import ingest, learning, moments, music, telegram_bot, video_editor
from app.services import social_publisher as sp
from app.utils import auth_helpers, runtime_settings
from app.utils.job_store import JobStore, get_store

H = {"X-API-Token": "test-token"}


def http(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------- B-01 LIVE_BUFFER_S was ignored
@pytest.mark.parametrize("setting,clip_s,kept", [(600, 30, 600), (20, 30, 90)])
def test_live_buffer_setting_reaches_the_recorder(monkeypatch, setting, clip_s, kept):
    monkeypatch.setenv("LIVE_BUFFER_S", str(setting))
    get_settings.cache_clear()
    got = {}

    class Buffer:
        def __init__(self, *a, **k):
            got.update(k)
            raise RuntimeError("stop here")
    monkeypatch.setattr(moments, "RollingBuffer", Buffer)
    monkeypatch.setattr(ingest, "resolve_streams", lambda src: (["x"], {}))
    job = get_store().create("source", source_type="live", source="local.mp4",
                             meta={"options": pipeline.clean_options(clip_seconds=clip_s)})
    pipeline.record_live(job)
    assert got["keep_s"] == kept


# ---------------------------------------------------------------- B-02 "Make public" lacked the permission
def test_youtube_sign_in_asks_for_permission_to_change_videos():
    assert "https://www.googleapis.com/auth/youtube.force-ssl" in auth_helpers.YOUTUBE_SCOPES


def test_old_youtube_sign_in_gets_a_clear_message(monkeypatch):
    monkeypatch.setattr(sp, "youtube_credentials", lambda: SimpleNamespace(scopes=auth_helpers.YOUTUBE_SCOPES[:2]))
    with pytest.raises(sp.PublishError, match="Connect YouTube"):
        sp.set_youtube_privacy("v1", "public")


# ---------------------------------------------------------------- B-04 a crash after posting posted again
def publishing_clip(tmp_path, monkeypatch, platform):
    video = tmp_path / "c.mp4"
    video.write_bytes(b"x")
    monkeypatch.setattr(sp, "publishers_configured", lambda: {platform: True})
    return get_store().create("clip", status="publishing", output_path=str(video), title="T",
                              meta={"format": "vertical", "duration": 20, "platforms": [platform]})


@pytest.mark.parametrize("platform", ["youtube", "instagram", "facebook", "tiktok"])
def test_post_id_survives_a_crash_right_after_posting(tmp_path, monkeypatch, platform):
    cid = publishing_clip(tmp_path, monkeypatch, platform)
    posts = []

    def upload(*a, on_id=None, **k):
        posts.append(1)
        on_id("post1")
        raise KeyboardInterrupt  # the process dies here
    monkeypatch.setattr(sp, f"upload_{platform}", upload)
    with pytest.raises(KeyboardInterrupt):
        pipeline.publish_clip(cid)
    assert get_store().get(cid)["meta"][f"{platform}_id"] == "post1"
    pipeline.publish_clip(cid)  # the queue delivers the task again
    assert len(posts) == 1 and get_store().get(cid)["status"] == "published"


def fake_facebook(final):
    def handler(req):
        if req.method == "GET":
            return final(req)
        return httpx.Response(200, json={"video_id": "V1", "success": True})
    return http(handler)


def test_facebook_reports_the_id_when_posted_and_takes_it_back_when_rejected(tmp_path):
    auth_helpers.save_facebook("P", "tok")
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")

    def cut(req):
        raise httpx.ConnectError("network gone")
    ids = []
    with pytest.raises(httpx.ConnectError):
        sp.upload_facebook(video, "d", client=fake_facebook(cut), poll_s=0, on_id=ids.append)
    assert ids == ["V1"]
    ids.clear()
    with pytest.raises(sp.PublishError):
        sp.upload_facebook(video, "d", poll_s=0, on_id=ids.append, client=fake_facebook(
            lambda r: httpx.Response(200, json={"status": {"video_status": "error"}})))
    assert ids == ["V1", None]


@pytest.mark.parametrize("status,ids_expected", [("PUBLISH_COMPLETE", ["p1"]), ("FAILED", ["p1", None])])
def test_tiktok_reports_the_id_after_the_upload(tmp_path, status, ids_expected):
    auth_helpers.save_tiktok("k", "s", "tok")
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")

    def handler(req):
        if req.url.path.endswith("/init/"):
            return httpx.Response(200, json={"data": {"publish_id": "p1", "upload_url": "https://up.example/x"}})
        if req.method == "PUT":
            return httpx.Response(201)
        return httpx.Response(200, json={"data": {"status": status}})
    ids = []
    try:
        sp.upload_tiktok(video, "t", client=http(handler), poll_s=0, on_id=ids.append)
    except sp.PublishError:
        assert status == "FAILED"
    assert ids == ids_expected


# ---------------------------------------------------------------- B-05 compilations were learned from
def test_learning_skips_compilations():
    old = time.time() - 30 * 86400
    clips = [{"id": "a", "meta": {"published_at": old, "views_youtube": 5}},
             {"id": "b", "meta": {"published_at": old, "views_youtube": 5, "compilation_of": ["x", "y"]}}]
    assert [r["id"] for r in learning._rows(clips, time.time())] == ["a"]


# ---------------------------------------------------------------- B-06 parallel writers lost each other's keys
def test_parallel_metadata_updates_are_all_kept(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    jid = JobStore(path).create("clip")

    def write(n):
        store = JobStore(path)  # its own connection, like another process
        for i in range(50):
            store.update(jid, meta={f"k{n}_{i}": i})
    threads = [threading.Thread(target=write, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(JobStore(path).get(jid)["meta"]) == 200


def test_a_failed_update_changes_nothing(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    jid = store.create("clip", meta={"a": 1})
    with pytest.raises(sqlite3.OperationalError):
        store.update(jid, meta={"a": 2}, no_such_column=1)
    store.update(jid, meta={"b": 1})
    assert store.get(jid)["meta"] == {"a": 1, "b": 1}


# ---------------------------------------------------------------- B-07 Instagram from the web app never refreshed
def test_instagram_connected_in_the_app_is_refreshed():
    auth_helpers.save_instagram("1", "old", "app1", "secret1")
    path = get_settings().secrets_dir / "instagram_token.json"
    path.write_text(json.dumps({"access_token": "old", "issued_at": time.time() - 40 * 86400}))
    seen = []

    def handler(req):
        seen.append((req.url.params["client_id"], req.url.params["client_secret"]))
        return httpx.Response(200, json={"access_token": "new"})
    assert auth_helpers.instagram_token(http(handler)) == "new"
    assert seen == [("app1", "secret1")] and json.loads(path.read_text())["access_token"] == "new"


# ---------------------------------------------------------------- B-09 the beat volume could not be changed
@pytest.mark.parametrize("volume", [0.5, 0.0])
def test_beat_volume_from_the_app_reaches_the_render(sample_video, monkeypatch, volume):
    r = TestClient(__import__("app.main", fromlist=["app"]).app).put("/api/settings", headers=H,
                                                                     json={"beat_volume": volume})
    assert r.status_code == 200 and r.json()["beat_volume"] == volume
    got = {}

    def render(*a, **k):
        got.update(k)
        raise RuntimeError("stop here")
    monkeypatch.setattr(video_editor, "render_clip", render)
    monkeypatch.setattr(music, "pick_track", lambda *a: None)
    monkeypatch.setattr("app.services.transcriber.transcribe_words", lambda *a, **k: [])
    pipeline.submit("upload", "g.mp4", raw_path=sample_video, options={"clips": 1, "clip_seconds": 15})
    assert got["music_volume"] == volume


def test_beat_volume_default_and_limits(monkeypatch):
    monkeypatch.setenv("BEAT_VOLUME", "0.3")
    get_settings.cache_clear()
    assert runtime_settings.beat_volume(runtime_settings.load()) == 0.3
    with pytest.raises(ValueError):
        runtime_settings.save({"beat_volume": 1.5})


# ---------------------------------------------------------------- B-10 Graph API v21.0 stops on 21 January 2027
@pytest.mark.parametrize("pinned,used", [(None, "v26.0"), ("v21.0", "v26.0"), ("20.0", "v26.0"), ("v25.0", "v25.0"),
                                         ("v27.0", "v27.0")])
def test_retired_graph_api_is_never_used(monkeypatch, pinned, used):  # not "env": that would replace the fixture
    if pinned:
        monkeypatch.setenv("GRAPH_API_VERSION", pinned)
    else:
        monkeypatch.delenv("GRAPH_API_VERSION", raising=False)
    get_settings.cache_clear()
    assert get_settings().graph_api_version == used


def test_meta_calls_use_the_current_version(tmp_path):
    auth_helpers.save_facebook("P", "tok")
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    paths = []

    def handler(req):
        paths.append(req.url.path)
        return httpx.Response(200, json={"video_id": "V1", "success": True, "status": {"video_status": "ready"}})
    sp.upload_facebook(video, "d", client=http(handler), poll_s=0)
    assert paths and all("/v26.0/" in p for p in paths)


# ---------------------------------------------------------------- the bot stayed off after a short network drop at startup
def test_the_bot_survives_a_network_drop_at_startup(monkeypatch):
    calls = []

    def api(method, **_):
        calls.append(method)
        if len(calls) == 1:
            raise httpx.ConnectError("connection reset")
        return []
    monkeypatch.setattr(telegram_bot, "_api", api)
    monkeypatch.setattr(telegram_bot.time, "sleep", lambda s: None)
    telegram_bot.poll_forever(None, None, None, stop=lambda: len(calls) >= 4)
    assert calls == ["deleteWebhook", "deleteWebhook", "getUpdates", "getUpdates"]
