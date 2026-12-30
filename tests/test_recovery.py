"""V-3: the database or the storage goes away while people and workers are busy, and comes back.

Both sit behind a small relay here that can be cut, like a cable. Killed workers are in test_jobs.py, a crash at each step
of posting in test_posts.py, and bringing back a backup in scripts/check_deploy.sh.
"""
import socket
import threading
import time
from urllib.parse import urlsplit

import pytest
from pg import database, db  # noqa: F401
from sqlalchemy import make_url
from test_engine_contract import hosted_world  # noqa: F401
from test_jobs import farm  # noqa: F401
from web import api, browser, join, outbox, s3_server, sql, storage  # noqa: F401

from app.config import get_settings
from app.core.db import get_engine


class Cable:
    def __init__(self, host, port):
        self.to, self.connected, self.open = (host, port), True, []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                a, _ = self.server.accept()
            except OSError:
                return
            if not self.connected:
                a.close()
                continue
            b = socket.create_connection(self.to)
            self.open += [a, b]
            for x, y in ((a, b), (b, a)):
                threading.Thread(target=self._copy, args=(x, y), daemon=True).start()

    @staticmethod
    def _copy(x, y):
        try:
            while data := x.recv(65536):
                y.sendall(data)
        except OSError:
            pass
        for s in (x, y):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def cut(self):
        self.connected = False
        for s in self.open:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.open.clear()

    def mend(self):
        self.connected = True


@pytest.fixture
def database_cable(db, database, monkeypatch):
    url = make_url(database.app)
    cable = Cable(url.host, url.port or 5432)
    monkeypatch.setenv("DATABASE_URL", url.set(host="127.0.0.1", port=cable.port).render_as_string(hide_password=False))
    get_settings.cache_clear()
    get_engine.cache_clear()
    yield cable
    cable.server.close()


@pytest.fixture
def storage_cable(storage, monkeypatch):
    url = urlsplit(storage[0].meta.endpoint_url)
    cable = Cable(url.hostname, url.port)
    monkeypatch.setenv("STORAGE_ENDPOINT", f"http://127.0.0.1:{cable.port}")
    get_settings.cache_clear()
    yield cable
    cable.server.close()


def test_the_api_says_so_while_the_database_is_away_and_goes_on_after(database_cable, api, browser, outbox):
    c = browser()
    join(c, outbox)
    database_cable.cut()
    r = c.get("/api/v1/me")
    assert r.status_code == 503 and r.json()["error"]["code"] == "unavailable" and r.headers["Retry-After"]
    assert c.get("/health").status_code == 503 and c.get("/health/work").status_code == 503
    assert c.get("/terms").status_code == 200  # pages without data still come
    database_cable.mend()
    assert c.get("/api/v1/me").status_code == 200, "still signed in"
    assert c.get("/health").status_code == 200


@pytest.mark.parametrize("what", ["database", "storage"])
def test_a_job_survives_it(what, database_cable, storage_cable, farm, db):
    farm.add()
    farm.worker()
    farm.wait(lambda: ("render", "running", 1) in farm.jobs())
    cable = {"database": database_cable, "storage": storage_cable}[what]
    cable.cut()
    time.sleep(20)
    cable.mend()
    farm.wait(farm.finished, 280)
    assert [(k, s) for k, s, _ in farm.jobs()] == [("ingest", "succeeded"), ("render", "succeeded"), ("render", "succeeded")]
    assert sql(db, "SELECT count(*), count(DISTINCT clip_id), max(version) FROM clip_versions") == [(2, 2, 1)]
    kept = {k for row in sql(db, "SELECT video_key, cover_key FROM clip_versions") for k in row} | {
        k for row in sql(db, "SELECT work_key, strip_key FROM clips") for k in row} | {k for (k,) in sql(db, "SELECT object_key FROM source_videos")}
    assert set(farm.objects()) == kept - {None}, "no files that belong to nothing"
