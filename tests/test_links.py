"""O-2: videos from links, for servers whose operator switched them on."""
import socket
import subprocess
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from pg import database, db  # noqa: F401
from test_content import FAST, boss, brand, project, work  # noqa: F401
from test_workspaces import agency, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app.config import get_settings
from app.core import filter_proxy, outbound
from app.modules.production import run
from app.services import ingest


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A public site, videos.test, that is really a folder on this computer. Every other name is looked up for real."""
    folder = tmp_path / "site"
    folder.mkdir()

    class Files(SimpleHTTPRequestHandler):
        def __init__(self, *a):
            super().__init__(*a, directory=str(folder))

        def do_GET(self):
            if self.path.startswith("/to/"):
                self.send_response(302)
                self.send_header("Location", self.path[4:])
                self.send_header("Content-Length", "0")
                return self.end_headers()
            super().do_GET()

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = filter_proxy._connect
    monkeypatch.setattr(filter_proxy, "_connect", lambda host, port: socket.create_connection(
        ("127.0.0.1", server.server_port)) if host == "videos.test" else real(host, port))
    yield folder, server.server_port
    server.shutdown()


def film(path, seconds=20):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s=320x240:r=10:d={seconds}", "-f", "lavfi",
                    "-i", f"sine=d={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(path)], check=True)


# ---------------------------------------------------------------- the way out
def test_the_proxy_reaches_the_public_internet_only(site):
    folder, port = site
    (folder / "a.txt").write_text("hello")
    with filter_proxy.running() as proxy, httpx.Client(proxy=proxy, trust_env=False, follow_redirects=True) as c:
        assert c.get("http://videos.test/a.txt").text == "hello"
        for inside in (f"http://127.0.0.1:{port}/a.txt", "http://localhost/a.txt", "http://169.254.169.254/latest",
                       "http://videos.test/to/http://127.0.0.1/a.txt", "http://10.0.0.1/"):
            assert c.get(inside).status_code == 403, inside
        with pytest.raises(httpx.ProxyError, match="403"):
            c.get("https://127.0.0.1/")
        with pytest.raises(httpx.ProxyError, match="403"):  # not a port of the web
            c.get(f"https://8.8.8.8:{port}/")


def test_a_tunnel_passes_bytes_both_ways(site):
    folder, _ = site
    (folder / "a.txt").write_text("hello")
    with filter_proxy.running() as proxy, socket.create_connection(("127.0.0.1", int(proxy.rsplit(":", 1)[1]))) as c:
        c.sendall(b"CONNECT videos.test:443 HTTP/1.1\r\n\r\n")
        assert b"200" in c.recv(100)
        c.sendall(b"GET /a.txt HTTP/1.0\r\n\r\n")
        got = b""
        while piece := c.recv(1000):
            got += piece
        assert got.endswith(b"hello")


def test_one_private_address_is_enough_to_refuse(monkeypatch):
    monkeypatch.setattr(outbound.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (x, 80)) for x in ("8.8.8.8", "10.0.0.1")])
    with pytest.raises(outbound.NotPublic):
        outbound.public_addresses("mixed.test", 80)


# ---------------------------------------------------------------- the whole way
@pytest.fixture
def studio(boss, site, monkeypatch):  # noqa: F811
    monkeypatch.setenv("VIDEO_LINKS", "1")
    get_settings.cache_clear()
    boss.project = project(boss, brand(boss)["id"], options=FAST)
    boss.folder = site[0]
    return boss


def add(p, name, **more):
    return p.ok("POST", "/links", project_id=p.project, url=f"http://videos.test/{name}", **more)


def test_a_link_becomes_clips(studio, db):  # noqa: F811
    film(studio.folder / "Morning-Talk.mp4")
    assert studio.get("/links") == {"allowed": True}
    made = add(studio, "Morning-Talk.mp4")
    assert made["bytes"] is None and made["job"]["status"] == "queued"
    again = studio("POST", "/links", project_id=studio.project, url="http://videos.test/Morning-Talk.mp4")
    assert code(again) == (409, "wrong_state")
    work()
    now = studio.get(f"/sources/{made['id']}")
    assert now["status"] == "ready", now["error"]
    assert now["title"] == "Morning-Talk" and now["bytes"] > 1000 and 19 < now["duration_s"] < 21
    steps = {s["key"]: s for s in now["progress"]}
    assert steps["download"]["state"] == "done" and "link" in steps["download"]["detail"]
    clips = studio.get(f"/clips?source_id={made['id']}")["items"]
    assert len(clips) == 1 and clips[0]["render_status"] == "ready"
    meta = sql(db, "SELECT engine_meta FROM source_videos")[0][0]
    assert meta["rights"]["risk"] and meta["fetched"] is True


def test_what_viewers_replayed_becomes_the_clips(studio, monkeypatch):
    film(studio.folder / "long.mp4", 200)
    real = ingest.download_url

    def with_graph(*a, **k):
        path, meta = real(*a, **k)
        points = [{"start_time": i * 10, "end_time": i * 10 + 10, "value": 1.0 if i == 12 else 0.1} for i in range(20)]
        return path, {**meta, "duration": 200, "heatmap": points}
    monkeypatch.setattr(ingest, "download_url", with_graph)
    made = add(studio, "long.mp4", title="My own title")
    work()
    now = studio.get(f"/sources/{made['id']}")
    assert (now["status"], now["title"]) == ("ready", "My own title"), now["error"]
    clip = studio.get(f"/clips?source_id={made['id']}")["items"][0]
    assert clip["why"]["by"] == "viewers" and clip["start_s"] < 125 < clip["end_s"]


def test_links_that_cannot_be_used_say_why(studio, monkeypatch, db):  # noqa: F811
    gone, inside = add(studio, "nothing.mp4"), studio.ok("POST", "/links", project_id=studio.project, url="http://127.0.0.1/a.mp4")
    work()
    for x in (gone, inside):
        now = studio.get(f"/sources/{x['id']}")
        assert now["status"] == "failed" and now["error"] and now["job"]["status"] == "failed", now
    for bad in ("file:///etc/passwd", "ftp://videos.test/a", "http://user:pw@videos.test/a", "videos.test/a", "http://a b/"):
        assert code(studio("POST", "/links", project_id=studio.project, url=bad)) == (422, "invalid"), bad
    film(studio.folder / "ok.mp4", 5)
    monkeypatch.setenv("HOSTED_MAX_UPLOAD_GB", "0")
    get_settings.cache_clear()
    big = add(studio, "ok.mp4")
    work()
    assert "up to 0 GB" in studio.get(f"/sources/{big['id']}")["error"]


def test_a_channel_is_refused_and_a_live_stream_waits(tmp_path, monkeypatch):
    import yt_dlp
    answer = {}
    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", lambda self, url, download: dict(answer))
    answer.update(_type="playlist", entries=[{"id": "1"}, {"id": "2"}])
    with pytest.raises(ValueError, match="channel or a playlist"):
        ingest.download_url("https://videos.test/c", tmp_path)
    answer.clear()
    answer.update(_type="playlist", entries=[{"id": "1", "is_live": True}])  # a single one in a wrapper is looked at itself
    with pytest.raises(ValueError, match="live stream"):
        ingest.download_url("https://videos.test/c", tmp_path)


def test_links_are_off_unless_switched_on(boss, monkeypatch, db):  # noqa: F811
    p = project(boss, brand(boss)["id"])
    assert boss.get("/links") == {"allowed": False}
    assert code(boss("POST", "/links", project_id=p, url="http://videos.test/a.mp4")) == (503, "not_configured")
    assert run.get_settings().video_links is False
