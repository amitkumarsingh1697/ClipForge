"""F-7: large uploads that survive a broken connection, and private files."""
import uuid

import pytest
from pg import database, db  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

import httpx

from app.core import storage as st
from app.modules.uploads import service

MB = 1024 * 1024


@pytest.fixture
def boss(storage, agency):
    b = agency()
    b.client = client(b, "Acme")
    return b


def begin(p, size=40 * MB, name="Talk.MP4", client_id=None):
    return p.ok("POST", "/uploads", client_id=client_id or p.client, name=name, bytes=size)


def send(p, up, numbers, data):
    size = up["part_bytes"]
    for x in p.ok("POST", f"/uploads/{up['id']}/parts", numbers=numbers)["items"]:
        r = httpx.put(x["url"], content=data[(x["number"] - 1) * size:x["number"] * size])
        assert r.status_code == 200, r.text


def test_an_upload_continues_after_a_broken_connection(boss, storage):
    s3, bucket = storage
    data = b"".join(bytes([i]) * MB for i in range(40))
    up = begin(boss)
    assert (up["part_bytes"], up["part_count"], up["status"]) == (16 * MB, 3, "open")
    send(boss, up, [1, 3], data)
    assert code(boss("POST", f"/uploads/{up['id']}/complete")) == (409, "parts_missing")
    assert boss.get(f"/uploads/{up['id']}")["parts_received"] == [1, 3]  # what the browser asks when it is back
    send(boss, up, [2], data)
    assert boss.ok("POST", f"/uploads/{up['id']}/complete")["status"] == "complete"
    assert boss.ok("POST", f"/uploads/{up['id']}/complete")["status"] == "complete"  # the answer got lost
    key = s3.list_objects_v2(Bucket=bucket)["Contents"][0]["Key"]
    assert key.startswith(f"org/{boss.org}/client/{boss.client}/source/") and "Talk" not in key and key.endswith(".mp4")
    assert s3.get_object(Bucket=bucket, Key=key)["Body"].read() == data
    assert [e["action"] for e in boss.get("/audit-events")["items"]].count("upload.completed") == 1
    assert code(boss("DELETE", f"/uploads/{up['id']}")) == (409, "wrong_state")
    assert code(boss("POST", f"/uploads/{up['id']}/parts", numbers=[1])) == (409, "wrong_state")


def test_a_server_that_stopped_after_joining(boss, storage, monkeypatch):
    up = begin(boss, 5)
    send(boss, up, [1], b"video")
    real = service.record
    monkeypatch.setattr(service, "record", lambda *a, **k: 1 / 0)
    assert boss("POST", f"/uploads/{up['id']}/complete").status_code == 500
    monkeypatch.setattr(service, "record", real)
    assert boss.ok("POST", f"/uploads/{up['id']}/complete")["status"] == "complete"


def test_a_short_part_does_not_count(boss, storage):
    s3, bucket = storage
    up = begin(boss, 20 * MB)
    row = s3.list_multipart_uploads(Bucket=bucket)["Uploads"][0]
    s3.upload_part(Bucket=bucket, Key=row["Key"], UploadId=row["UploadId"], PartNumber=1, Body=b"too short")
    assert boss.get(f"/uploads/{up['id']}")["parts_received"] == []
    url = boss.ok("POST", f"/uploads/{up['id']}/parts", numbers=[2])["items"][0]["url"]
    assert "content-length" in url.lower()  # the size is signed


@pytest.mark.parametrize("body,answer", [
    ({"name": "notes.pdf"}, (415, "unsupported_type")), ({"name": "video"}, (415, "unsupported_type")),
    ({"bytes": 11 * 1024 ** 3}, (413, "too_large")), ({"bytes": 0}, (422, "invalid")),
    ({"name": "../../x.mp4"}, (422, "invalid")), ({"client_id": str(uuid.uuid4())}, (404, "not_found"))])
def test_refused_uploads(boss, storage, body, answer):
    s3, bucket = storage
    r = boss("POST", "/uploads", **{"client_id": boss.client, "name": "v.mp4", "bytes": 5} | body)
    assert code(r) == answer
    assert "Uploads" not in s3.list_multipart_uploads(Bucket=bucket)


def test_only_people_on_the_client_can_continue_it(boss, hire):
    other = client(boss, "Bolt")
    ed, viewer = hire(boss, "ed", "editor", [other]), hire(boss, "vi", "viewer", [boss.client])
    up = begin(boss)["id"]
    for method, path, body in (("GET", "", {}), ("POST", "/parts", {"numbers": [1]}), ("POST", "/complete", {}), ("DELETE", "", {})):
        assert code(ed(method, f"/uploads/{up}{path}", **body)) == (404, "not_found")
        assert code(viewer(method, f"/uploads/{up}{path}", **body)) == (403, "forbidden")
    assert code(ed("POST", "/uploads", client_id=boss.client, name="v.mp4", bytes=5)) == (404, "not_found")
    assert code(boss("POST", f"/uploads/{up}/parts", numbers=[4])) == (422, "invalid")


def test_cancelled_and_forgotten_uploads_leave_nothing(boss, storage, db):
    s3, bucket = storage
    kept, cancelled, old = begin(boss)["id"], begin(boss)["id"], begin(boss)["id"]
    boss.ok("DELETE", f"/uploads/{cancelled}")
    sql(db, "UPDATE uploads SET expires_at = now() - interval '1 second' WHERE id = :id", id=old)
    assert code(boss("POST", f"/uploads/{old}/parts", numbers=[1])) == (409, "wrong_state")
    assert service.remove_expired() == 1 and service.remove_expired() == 0
    assert [str(r[0]) for r in sql(db, "SELECT id FROM uploads")] == [kept]
    assert len(s3.list_multipart_uploads(Bucket=bucket)["Uploads"]) == 1


def test_part_sizes_stay_inside_the_storage_limits():
    for size in (1, 5 * 1024 ** 3, 200 * 1024 ** 3, 5 * 1024 ** 4):
        part = st.part_size(size)
        assert part >= 16 * MB and -(-size // part) <= 10_000


def test_links_expire_and_name_the_download_safely(storage, tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("hello")
    st.put("org/x/a", f, "text/plain")
    url = st.link("org/x/a", "video/mp4", 'my "clip"\r\nSet-Cookie: x.mp4')
    assert "X-Amz-Expires=600" in url
    r = httpx.get(url)
    assert r.text == "hello" and r.headers["content-disposition"] == 'attachment; filename="my _clip___Set-Cookie_ x.mp4"'
    st.fetch("org/x/a", tmp_path / "new" / "b.txt")
    st.delete("org/x/a")
    assert st.size("org/x/a") is None and (tmp_path / "new" / "b.txt").read_text() == "hello"


def test_preparing_the_bucket(storage, monkeypatch, capsys):
    from app.config import get_settings

    s3, bucket = storage
    monkeypatch.setenv("PUBLIC_URL", "https://app.example.com/")
    get_settings.cache_clear()
    st._main()
    assert s3.get_bucket_cors(Bucket=bucket)["CORSRules"][0]["AllowedOrigins"] == ["https://app.example.com"]
    assert s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"][0]["AbortIncompleteMultipartUpload"]
    assert "works" in capsys.readouterr().out and "Contents" not in s3.list_objects_v2(Bucket=bucket)


def test_without_storage_it_says_so(agency):
    b = agency()
    c = client(b, "Acme")
    assert code(b("POST", "/uploads", client_id=c, name="v.mp4", bytes=5)) == (503, "not_configured")
