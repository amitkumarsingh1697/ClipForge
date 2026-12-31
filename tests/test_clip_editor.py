"""W-3: what the clip editor changes is in the finished video, and every change is a new version."""
import httpx
import pytest
from pg import database, db  # noqa: F401
from test_content import FAST, boss, brand, pixel, project, stored, uploaded, work  # noqa: F401
from test_workspaces import agency, hire, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, sql, storage  # noqa: F401

from app import pipeline
from app.modules.content import captions
from app.modules.production import jobs
from app.services.transcriber import Word
from app.utils.media import probe

SAID = "This is the moment. Nobody saw it coming, not even him".split()


@pytest.fixture
def heard(monkeypatch):
    """Speech recognition that hears one word a second, and says which part it listened to."""
    asked = []

    def transcript(raw, start, end, rs):
        asked.append((start, end))
        return [Word(i + 0.1, i + 0.7, SAID[int(start + i) % len(SAID)]) for i in range(int(end - start))]
    monkeypatch.setattr(pipeline, "_transcript", transcript)
    return asked


@pytest.fixture
def clip(boss, sample_video, heard):
    b = brand(boss, kit={"formats": ["vertical"]})
    boss.ok("POST", "/sources", project_id=project(boss, b["id"], options=FAST | {"captions": True}),
            upload_id=uploaded(boss, sample_video.read_bytes()))
    work()
    return boss.get("/clips")["items"][0]


def saved(p, path, to, version=None):
    media = p.get(f"{path}/media" + (f"?version={version}" if version else ""))
    to.write_bytes(httpx.get(media["video_url"]).content)
    return to


def white(video, height=1920):
    """Is the white box of the test video in the picture, anywhere across it?"""
    return any(min(pixel(video, x, height // 2)) > 200 for x in range(20, 1060, 60))


def test_lines_and_words():
    kept = [[0.0, 0.4, "Hello"], [0.5, 0.9, "wrold."], [1.0, 1.4, "How"], [1.4, 1.8, "are"], [3.0, 3.5, "you"]]
    lines = captions.lines(kept)
    assert [x["text"] for x in lines] == ["Hello wrold.", "How are", "you"]  # a full stop, and a pause
    assert captions.words(kept, lines) == kept
    lines[0]["text"] = "Hello world."
    assert captions.words(kept, lines)[1] == [0.5, 0.9, "world."]  # the times stay
    lines[1]["text"] = "How on earth are"
    found = captions.words(kept, lines)
    assert [w[2] for w in found] == ["Hello", "world.", "How", "on", "earth", "are", "you"]
    assert found[2][0] == 1.0 and abs(found[5][1] - 1.8) < 0.01 and found == sorted(found)
    lines[1]["text"] = " "
    assert [w[2] for w in captions.words(kept, lines)] == ["Hello", "world.", "you"]
    assert captions.words(kept, []) == [] == captions.lines([])


def test_the_editor_changes_the_video(boss, clip, heard, storage, tmp_path):
    path = f"/clips/{clip['id']}"
    now = boss.get(f"{path}/editing")
    assert (now["version"], now["start_s"], now["end_s"], now["crop"]) == (1, clip["start_s"], clip["end_s"], None)
    assert 0 < now["crop_at"] <= 1 and now["effects"]["captions"] and not now["effects"]["beat"]
    assert now["source"] | {"duration_s": 90} == {"available": True, "joined": False, "duration_s": 90, "width": 1280, "height": 720}
    # The piece to edit with reaches further than the clip
    copy = now["work_copy"]
    assert copy["start_s"] == max(0, clip["start_s"] - 30) and copy["end_s"] > clip["end_s"] + 5
    (tmp_path / "work.mp4").write_bytes(httpx.get(copy["video_url"]).content)
    info = probe(tmp_path / "work.mp4")
    assert info.height == 480 and abs(info.duration - (copy["end_s"] - copy["start_s"])) < 0.3
    assert httpx.get(copy["strip_url"]).content[:2] == b"\xff\xd8"
    assert white(saved(boss, path, tmp_path / "1.mp4"))  # the engine follows what moves

    # A person decides what part of the picture is shown, and corrects the captions
    lines = now["lines"]
    around = pipeline.AROUND_S + 0.5  # a little more than the clip was listened to, to find the ends of sentences
    assert lines and all(clip["start_s"] - around <= x["start_s"] < x["end_s"] <= clip["end_s"] + around for x in lines)
    lines[0]["text"] = lines[0]["text"].replace(lines[0]["text"].split()[0], "CORRECTED", 1)
    boss.ok("POST", f"{path}/versions", base_version=1, crop=0, lines=lines, zoom=False)
    assert work() == 1
    now = boss.get(f"{path}/editing")
    assert (now["version"], now["crop"], now["crop_at"]) == (2, 0, 0) and now["lines"] == lines
    assert not white(saved(boss, path, tmp_path / "2.mp4"))
    assert now["crop_path"] == [[0, 0]] and now["crop_moves"] == []
    assert len(heard) == 1  # nothing is listened to twice

    # A longer clip: only what is new is added to the corrected captions
    boss.ok("POST", f"{path}/versions", base_version=2, start_s=clip["start_s"] - 10, crop=None,
            crop_moves=[{"at_s": clip["end_s"] - 1, "crop": 0}])
    assert work() == 1
    now = boss.get(f"{path}/editing")
    said = " ".join(x["text"] for x in now["lines"])
    assert len(heard) == 2 and said.count("CORRECTED") == 1 and now["lines"][0]["start_s"] < clip["start_s"]
    assert now["crop"] is None and now["crop_at"] > 0 and white(saved(boss, path, tmp_path / "3.mp4"))

    assert now["crop_moves"] == [{"at_s": clip["end_s"] - 1, "crop": 0}] and now["crop_path"][-1][1] == 0

    versions = boss.get(f"{path}/versions")["items"]
    assert [v["version"] for v in versions] == [3, 2, 1] and len({v["content_hash"] for v in versions}) == 3
    assert "words" not in versions[0]["edit_spec"] and versions[1]["edit_spec"]["crop"] == 0


def test_wrong_edits_are_refused(boss, clip):
    path = f"/clips/{clip['id']}/versions"
    a, b = {"start_s": 10, "end_s": 12, "text": "one"}, {"start_s": 11, "end_s": 13, "text": "two"}
    for bad in ({"crop": 1.2}, {"crop": -0.1}, {"lines": [a, b]}, {"lines": [a | {"end_s": 9}]},
                {"lines": [a | {"end_s": 500}]}, {"lines": [a | {"text": "x\ny"}]}):
        assert code(boss("POST", path, base_version=1, **bad)) == (422, "invalid"), bad
    assert boss.get("/clips")["items"][0]["version"] == 1


def test_going_back_to_an_older_version(boss, clip, storage, monkeypatch):
    path = f"/clips/{clip['id']}"
    before = boss.get(f"{path}/editing")
    v1 = boss.get(f"{path}/versions")["items"][0]
    boss.ok("POST", f"{path}/versions", base_version=1, title="Other", hook="Look", crop=0, end_s=clip["end_s"] - 4)
    assert code(boss("POST", f"{path}/versions/1/restore", base_version=1)) == (409, "wrong_state")
    work()
    assert code(boss("POST", f"{path}/versions/1/restore", base_version=1)) == (409, "version_changed")
    assert code(boss("POST", f"{path}/versions/2/restore", base_version=2)) == (409, "wrong_state")
    assert code(boss("POST", f"{path}/versions/7/restore", base_version=2)) == (404, "not_found")

    now = boss.ok("POST", f"{path}/versions/1/restore", base_version=2)
    assert (now["version"], now["title"], now["end_s"], now["render_status"]) == (3, clip["title"], clip["end_s"], "ready")
    v3 = boss.get(f"{path}/versions")["items"][0]
    assert v3["content_hash"] == v1["content_hash"] and work() == 0  # the same video, at once
    after = boss.get(f"{path}/editing")
    same = ("title", "hook", "crop", "crop_at", "start_s", "end_s", "lines", "effects")
    assert {k: after[k] for k in same} == {k: before[k] for k in same}

    # An edit that can't be rendered does not cost the finished clip
    boss.ok("POST", f"{path}/versions", base_version=3, hook="Broken")
    with monkeypatch.context() as m:
        m.setattr(pipeline.video_editor, "render_clip", lambda *a, **k: 1 / 0)
        work()
    assert boss.get(path)["render_status"] == "failed"
    now = boss.ok("POST", f"{path}/versions/3/restore", base_version=3)
    assert (now["version"], now["render_status"], now["error"], now["job"]) == (4, "ready", None, None)
    assert boss.get(f"{path}/editing")["hook"] == before["hook"]


def test_the_original_is_gone(boss, clip, storage, db, hire):  # noqa: F811
    from app.modules.content import service

    path = f"/clips/{clip['id']}"
    sql(db, "UPDATE source_videos SET created_at = now() - interval '400 days'")
    assert service.expire_sources() == 1
    jobs.remove_unused_files()
    assert len(stored(storage)) == 2  # the finished video and its cover: no piece of the original is left
    now = boss.get(f"{path}/editing")
    assert now["work_copy"] is None and not now["source"]["available"]
    assert code(boss("POST", f"{path}/versions", base_version=1, crop=0)) == (409, "source_expired")
    boss.ok("POST", f"{path}/versions", base_version=1, title="Still possible")
    # Who may only look can't open the editor
    viewer = hire(boss, "vi", "reviewer", [boss.client])
    assert code(viewer("GET", f"{path}/editing")) == (403, "forbidden")
