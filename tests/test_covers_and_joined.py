"""An own picture on the cover, one video out of several clips, and what is known about the rights to a video."""
import subprocess

import httpx
import pytest
from pg import database, db  # noqa: F401
from test_clip_editor import clip, heard, saved  # noqa: F401
from test_content import boss, pixel, work  # noqa: F401
from test_workspaces import agency, hire, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app.services import checks
from app.utils.media import probe

JPEG = {"Content-Type": "image/jpeg"}


@pytest.fixture
def green(tmp_path):
    def make(size="900x1600", name="green.jpg"):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=0x00c000:s={size}", "-frames:v", "1",
                        str(tmp_path / name)], check=True)
        return (tmp_path / name).read_bytes()
    return make


def put(p, clip_id, data, **headers):
    return p.c.post(f"/api/v1/orgs/{p.org}/clips/{clip_id}/pictures", content=data, headers=JPEG | headers)


def cover(p, path, to):
    to.write_bytes(httpx.get(p.get(f"{path}/media")["cover_url"]).content)
    return pixel(to, 40, 1000, at=0)


def is_green(rgb):
    return rgb[1] > 150 and rgb[0] < 60 and rgb[2] < 60


def test_an_own_cover(boss, clip, green, storage, tmp_path):  # noqa: F811
    path = f"/clips/{clip['id']}"
    assert not is_green(cover(boss, path, tmp_path / "1.jpg")) and boss.get(f"{path}/editing")["cover_picture"] is None
    made = put(boss, clip["id"], green())
    assert made.status_code == 201, made.text
    picture = made.json()
    assert httpx.get(picture["url"]).content[:3] == b"\xff\xd8\xff"
    boss.ok("POST", f"{path}/versions", base_version=1, cover_picture=picture["id"], cover_text="Mine")
    assert work() == 1
    assert is_green(cover(boss, path, tmp_path / "2.jpg"))
    assert boss.get(f"{path}/editing")["cover_picture"]["id"] == picture["id"]
    # It stays with other edits, and a moment of the clip replaces it
    boss.ok("POST", f"{path}/versions", base_version=2, cover_text="Still mine")
    work()
    assert is_green(cover(boss, path, tmp_path / "3.jpg"))
    boss.ok("POST", f"{path}/versions", base_version=3, cover_time=2)
    work()
    assert not is_green(cover(boss, path, tmp_path / "4.jpg")) and boss.get(f"{path}/editing")["cover_picture"] is None
    # An older version brings it back
    boss.ok("POST", f"{path}/versions/2/restore", base_version=4)
    assert boss.get(f"{path}/editing")["cover_picture"]["id"] == picture["id"]


def test_wrong_covers_are_refused(boss, clip, green, storage):  # noqa: F811
    assert code(put(boss, clip["id"], b"GIF89a" + b"x" * 50)) == (415, "unsupported_type")
    assert code(put(boss, clip["id"], b"\xff\xd8\xff" + b"\xff" * 50)) == (415, "unsupported_type")
    assert code(put(boss, clip["id"], b"\xff\xd8\xff" + b"x" * 2_500_000)) == (413, "too_large")
    assert code(put(boss, clip["id"], green("100x100", "small.jpg"))) == (422, "invalid")
    elsewhere = "00000000-0000-4000-8000-000000000000"
    assert code(boss("POST", f"/clips/{clip['id']}/versions", base_version=1, cover_picture=elsewhere)) == (422, "invalid")


def second(boss, clip):  # noqa: F811
    """Another finished clip in the same project."""
    boss.ok("POST", "/sources", project_id=clip["project_id"], upload_id=boss.again())
    work()
    return next(c for c in boss.get("/clips")["items"] if c["id"] != clip["id"])


def test_clips_become_one_video(boss, clip, storage, sample_video, tmp_path, db):  # noqa: F811
    from test_content import uploaded
    boss.again = lambda: uploaded(boss, sample_video.read_bytes(), clip["client_id"])
    other = second(boss, clip)
    new = boss.ok("POST", "/clips/join", clip_ids=[other["id"], clip["id"]], title="Best of")
    assert (new["joined"], new["version"], new["review_status"], new["title"]) == (2, 0, "draft", "Best of")
    assert work() == 1
    path = f"/clips/{new['id']}"
    done = boss.get(path)
    assert (done["render_status"], done["version"], done["error"]) == ("ready", 1, None)
    assert all(s["state"] == "done" for s in done["progress"])
    assert abs(probe(saved(boss, path, tmp_path / "all.mp4")).duration - clip["duration_s"] - other["duration_s"]) < 0.5
    # The captions of the second one come after the first one
    lines = boss.c.get(f"/api/v1/orgs/{boss.org}{path}/subtitles?format=vtt").text
    apart = [boss.c.get(f"/api/v1/orgs/{boss.org}/clips/{c['id']}/subtitles?format=vtt").text for c in (other, clip)]
    assert lines.count("-->") == sum(t.count("-->") for t in apart)
    assert not {"duplicate", "hook"} & {c["kind"] for c in boss.get(f"{path}/checks")["items"]}
    # Its picture is what it is. Its texts can change
    assert boss.get(f"{path}/editing")["source"] | {"available": False, "joined": True} == boss.get(f"{path}/editing")["source"]
    assert code(boss("POST", f"{path}/versions", base_version=1, zoom=False)) == (409, "wrong_state")
    assert boss.ok("POST", f"{path}/versions", base_version=1, title="Better")["version"] == 2
    # The others stay as they were, and it stays without them
    assert boss.get(f"/clips/{clip['id']}")["version"] == clip["version"]
    assert code(boss("POST", "/clips/join", clip_ids=[new["id"], clip["id"]])) == (409, "wrong_state")
    boss("DELETE", f"/clips/{clip['id']}")
    assert httpx.get(boss.get(f"{path}/media")["video_url"]).status_code == 200


def test_only_clips_that_somebody_may_see_are_joined(boss, clip, hire, storage, sample_video):  # noqa: F811
    from test_content import uploaded
    boss.again = lambda: uploaded(boss, sample_video.read_bytes(), clip["client_id"])
    both = [clip["id"], second(boss, clip)["id"]]
    elsewhere = boss.ok("POST", "/clients", name="Elsewhere")["id"]
    ed = hire(boss, "ed", "editor", [elsewhere])
    assert code(ed("POST", "/clips/join", clip_ids=both)) == (404, "not_found")
    assert len(boss.get("/clips")["items"]) == 2


def test_a_clip_deleted_before_they_are_joined(boss, clip, storage, sample_video):  # noqa: F811
    from test_content import uploaded
    boss.again = lambda: uploaded(boss, sample_video.read_bytes(), clip["client_id"])
    other = second(boss, clip)
    assert code(boss("POST", "/clips/join", clip_ids=[clip["id"]])) == (422, "invalid")
    assert code(boss("POST", "/clips/join", clip_ids=[clip["id"], clip["id"]])) == (422, "invalid")
    new = boss.ok("POST", "/clips/join", clip_ids=[clip["id"], other["id"]])
    boss("DELETE", f"/clips/{other['id']}")
    work()
    found = boss.get(f"/clips/{new['id']}")
    assert found["render_status"] == "failed" and "deleted" in found["error"]


def test_rights_are_a_reminder():
    risk = {"risk": "high", "reasons": ["It contains a credited music track."], "advice": [], "monetised": "unknown"}
    kinds = lambda r: [c["kind"] for c in checks.find({}, start=0, end=20, title="x", rights=r)]  # noqa: E731
    assert kinds(risk)[0] == "rights" and "rights" not in kinds(risk | {"risk": "low"}) + kinds(None)
