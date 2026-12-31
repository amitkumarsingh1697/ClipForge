"""P-6 Live Studio: moments, choosing them, going on after an interruption, and disk use with limits."""
import itertools
import json
import os
import shutil
import subprocess
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import live, pipeline
from app.config import get_settings
from app.services import highlight_ai, ingest, moments
from app.services.transcriber import Word
from app.utils.job_store import get_store


@pytest.fixture(scope="session")
def piece(tmp_path_factory):
    """Ten seconds of a stream."""
    f = tmp_path_factory.mktemp("live") / "piece.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=10:d=10", "-f", "lavfi", "-i",
                    "sine=440:d=10,volume=0.1", "-pix_fmt", "yuv420p", "-g", "10", "-c:a", "aac", str(f)], check=True)
    return f


class Clock:
    """time.time and time.sleep for the watcher, so that hours pass at once."""
    def __init__(self):
        self.now = time.time()

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += max(s, 0.5)


@pytest.fixture
def stream(monkeypatch, piece):
    """Streams as lists of connections. Each connection is a number of pieces, and how it ends:
    "end", "lost" (the recorder stops), "stall" (nothing comes any more), "refused"."""
    clock = Clock()
    monkeypatch.setattr(live, "time", SimpleNamespace(time=clock, sleep=clock.sleep))
    monkeypatch.setattr(pipeline, "_dispatch", lambda task, job_id: sent.append((task, job_id)))
    sent, on_sleep = [], []
    s = SimpleNamespace(clock=clock, sent=sent, connections=[], loud=set(), limits=[], still_live=True, n=0, each=None)

    class Buffer(moments.RollingBuffer):
        def __init__(self, urls, headers, out_dir, segment_s=10, keep_s=300, max_s=0, realtime_input=False):
            s.limits.append(max_s)
            how = s.connections.pop(0)
            if how[1] == "refused":
                raise ConnectionError("connection refused")
            self.left, self.how = how
            self.out_dir, self.segment_s = out_dir, segment_s
            self.wrap = max(4, keep_s // segment_s)
            self.segments = moments.collections.deque(maxlen=self.wrap - 1)
            self.count, self.total_s, self.first_wall, self.next = 0, 0.0, clock.now, clock.now + 10
            self.proc = SimpleNamespace(returncode=0)
            out_dir.mkdir(parents=True, exist_ok=True)

        @property
        def running(self):
            return self.left > 0 or self.how == "stall"

        def poll(self):
            if s.each:
                s.each()
            new = []
            while self.left and clock.now >= self.next:
                f = self.out_dir / f"buf_{self.count % self.wrap:03d}.mp4"
                shutil.copy(piece, f)
                seg = {"file": f, "dur": 10.0, "wall_start": self.next - 10, "wall_end": self.next, "n": s.n}
                self.first_wall = seg["wall_start"] if not self.count else self.first_wall
                self.next += 10
                self.left -= 1
                self.count += 1
                s.n += 1
                self.total_s += 10
                self.segments.append(seg)
                new.append(seg)
            return new

        def stop(self):
            self.left, self.how = 0, "end"

        def cleanup(self):
            for f in self.out_dir.glob("buf_*.mp4"):
                f.unlink()

    monkeypatch.setattr(moments, "RollingBuffer", Buffer)
    monkeypatch.setattr(ingest, "resolve_streams", lambda src: (["x"], {}))
    monkeypatch.setattr(ingest, "probe_url", lambda src: {"title": "A stream", "live_status": "is_live" if s.still_live or not s.n else "was_live"})
    monkeypatch.setattr(live.rights, "check_url", lambda src: None)
    counter = itertools.count()
    monkeypatch.setattr(highlight_ai, "segment_levels", lambda f, tmp: {
        "peak": 1.0 if next(counter) in s.loud else 0.1, "per_s": [0.1] * 10, "reaction": 0.0})
    monkeypatch.setattr(highlight_ai, "find_highlights", lambda f, tmp, **k: [highlight_ai.Highlight(5.0, 25.0, 1.0)])

    def begin(source="https://example.com/channel", **options):
        return get_store().create("source", source_type="live", source=source,
                                  meta={"options": pipeline.clean_options(clip_seconds=20, **options)})
    s.begin = begin
    del on_sleep
    return s


@pytest.fixture
def client():
    from app.main import app  # it makes its folders when it is imported
    return TestClient(app, headers={"X-API-Token": "test-token"})


def state(job_id):
    job = get_store().get(job_id)
    return job, job["meta"]["live"]


def kinds(live_state):
    return [e["kind"] for e in live_state["events"]]


def test_moments_wait_for_a_person(stream, client):
    stream.connections, stream.loud, stream.still_live = [(20, "end")], {10}, False
    job_id = stream.begin(pick_first=True)
    assert live.watch(job_id) == [] and stream.sent == []
    page = client.get(f"/api/live/{job_id}").json()
    m, = page["moments"]
    assert page["status"] == "done" and page["title"] == "A stream" and page["live"]["state"] == "ended"
    assert (m["status"], m["start_s"], m["end_s"], m["has_video"], m["clips"]) == ("waiting", 5, 25, True, []) and "louder" in m["reason"]
    assert m["length_s"] >= 60 and 60 <= m["at_s"] <= 90  # with some more around it
    assert kinds(page["live"]) == ["start", "moment", "end"] and page["live"]["watched_s"] == 200
    assert client.get(f"/media/moment/{m['id']}.mp4").headers["content-type"] == "video/mp4"
    assert client.get("/api/jobs").json()[0]["moments_waiting"] == 1 and "live" not in client.get("/api/jobs").json()[0]["meta"]
    # A person takes another part of it
    go = f"/api/live/moments/{m['id']}/clip"
    assert client.post(go, json={"start_s": 5, "end_s": 6}).status_code == 409
    made = client.post(go, json={"start_s": 8, "end_s": 28}).json()["clips"]
    clip = get_store().get(made[0])
    assert (clip["start_s"], clip["end_s"], clip["raw_path"]) == (8, 28, get_store().get(m["id"])["raw_path"])
    assert stream.sent == [("render_clip_task", made[0])] and "louder" in clip["meta"]["live_reason"]
    assert client.post(go, json={"start_s": 8, "end_s": 28}).status_code == 409  # pressed twice
    assert client.post(go, json={"start_s": 20, "end_s": 40}).status_code == 200
    assert len(client.get(f"/api/live/{job_id}").json()["moments"][0]["clips"]) == 2
    assert client.post(f"/api/live/moments/{m['id']}/drop").status_code == 409
    assert client.post("/api/live/moments/nothing/drop").status_code == 404 == client.get("/api/live/nothing").status_code


def test_without_choosing_moments_become_clips_at_once(stream):
    stream.connections, stream.loud, stream.still_live = [(20, "end")], {10}, False
    job_id = stream.begin()
    clip, = live.watch(job_id)
    assert stream.sent == [("render_clip_task", clip)] and [m["status"] for m in get_store().moments(job_id)] == ["made"]
    assert [c["id"] for c in get_store().children(job_id)] == [clip]


def test_dropping_deletes_the_video(stream, client):
    stream.connections, stream.loud, stream.still_live = [(20, "end")], {10}, False
    job_id = stream.begin(pick_first=True)
    live.watch(job_id)
    m, = get_store().moments(job_id)
    assert client.post(f"/api/live/moments/{m['id']}/drop").status_code == 200 and not os.path.exists(m["raw_path"])
    assert client.post(f"/api/live/moments/{m['id']}/clip", json={"start_s": 0, "end_s": 20}).status_code == 409
    assert client.get(f"/media/moment/{m['id']}.mp4").status_code == 404


@pytest.mark.parametrize("how", ["lost", "stall"])
def test_a_lost_connection_is_tried_again(stream, how):
    stream.connections = [(12, how), (0, "refused"), (0, "refused"), (12, "end")]
    stream.loud = {18}

    def over():
        stream.still_live = bool(stream.connections)
    stream.each = over
    job_id = stream.begin()
    assert len(live.watch(job_id)) == 1
    job, s = state(job_id)
    assert job["status"] == "done" and kinds(s) == ["start", "lost", "back", "moment", "end"]
    assert s["watched_s"] == 240 and len(s["gaps"]) == 1 and s["missed_s"] == s["gaps"][0]["s"] > 5
    assert s["gaps"][0]["at"] == 120 and stream.limits[-1] == stream.limits[0] - 120  # the longest time counts all of it
    assert get_store().moments(job_id)[0]["meta"]["at_s"] > 120 + s["missed_s"]


@pytest.mark.parametrize("how", ["refused", "lost"])  # lost: it connects, but nothing arrives
def test_a_connection_that_does_not_come_back(stream, how):
    stream.connections = [(12, "lost")] + [(0, how)] * 100
    stream.loud = {11}  # just before the connection was lost: saved with what there is
    job_id = stream.begin()
    live.watch(job_id)
    job, s = state(job_id)
    assert job["status"] == "failed" and "did not come back for 10 minutes" in job["error"] and s["state"] == "failed"
    assert kinds(s) == ["start", "moment", "lost", "problem"]
    assert len(get_store().moments(job_id)) == 1 and not list((get_settings().live_dir / job_id).glob("buf_*"))


def test_stopping_while_it_reconnects(stream):
    stream.connections = [(12, "lost")] + [(0, "refused")] * 100
    job_id = stream.begin()

    def stop():
        if len(stream.connections) < 100:
            get_store().update(job_id, meta={"stop_requested": True})
    stream.clock.sleep = lambda s, was=stream.clock.sleep: (was(s), stop())
    live.time.sleep = stream.clock.sleep
    live.watch(job_id)
    job, s = state(job_id)
    assert job["status"] == "done" and s["events"][-1]["text"] == "You stopped watching"


def test_a_restart_goes_on(stream, client):
    stream.connections = [(12, "stall")]
    job_id = stream.begin()

    def crash():
        if stream.n == 12 and stream.clock.now > crash.until:
            raise SystemExit
    crash.until = stream.clock.now + 125
    stream.each = crash
    with pytest.raises(SystemExit):
        live.watch(job_id)
    store = get_store()
    store.update(job_id, status="recording")  # what a killed process leaves
    old = store.create("source", status="recording", source_type="live", source="https://example.com/old",
                       meta={"live": {"seen_at": stream.clock.now - 7200}})
    stream.clock.now += 300
    again = live.interrupted()
    store.mark_interrupted()
    live.go_on(again)
    assert again == [job_id] and stream.sent == [("record_live_task", job_id)] and store.get(old)["status"] == "failed"
    stream.each, stream.connections, stream.loud, stream.still_live = None, [(12, "end")], {13}, False
    assert len(live.watch(job_id)) == 1  # it still knows what is normal: the second piece is enough
    job, s = state(job_id)
    assert job["status"] == "done" and kinds(s) == ["start", "back", "moment", "end"] and s["missed_s"] >= 295 and s["watched_s"] == 240


def test_a_person_marks_a_moment(stream, client):
    stream.connections = [(20, "stall")]
    job_id = stream.begin()
    marked = []

    def press():
        if stream.n == 12 and not marked:
            marked.append(client.post(f"/api/live/{job_id}/mark").status_code)
            get_store().update(job_id, meta={"mark": {"at": stream.clock.now}})
        if stream.n == 20:
            client.post(f"/ingest/live/{job_id}/stop")
    stream.each = press
    assert len(live.watch(job_id)) == 1 and marked == [200]
    assert get_store().moments(job_id)[0]["meta"]["reason"] == "you marked it"
    assert kinds(state(job_id)[1]) == ["start", "mark", "moment", "end"]
    assert client.post(f"/api/live/{job_id}/mark").status_code == 409


def test_words_to_listen_for(stream, monkeypatch):
    stream.connections, stream.still_live = [(15, "end")], False
    said = {8: "and this is a World Record now"}
    monkeypatch.setattr(pipeline, "_transcript", lambda f, a, b, rs: [
        Word(i, i + 0.5, w) for i, w in enumerate(said.get(f_n(f), "nothing much").split())])
    order = itertools.count()

    def f_n(_):
        return next(order)

    class Now:  # the listener without its thread
        left_out, error = 0, None

        def __init__(self, heard):
            self.heard = heard

        def add(self, seg):
            self.heard(seg["wall_start"], pipeline._transcript(seg["file"], 0, 10, {}))

        def stop(self):
            pass
    monkeypatch.setattr(live, "Listener", Now)
    job_id = stream.begin(live_transcript=True, listen_for="World record, goal", pick_first=True)
    live.watch(job_id)
    m, = get_store().moments(job_id)
    assert m["meta"]["reason"] == "“world record” was said" and "World Record" in m["meta"]["said"]
    assert len(state(job_id)[1]["lines"]) == 15


def test_a_slow_computer_leaves_pieces_out():
    import threading
    go, got = threading.Event(), []
    was, pipeline._transcript = pipeline._transcript, lambda f, a, b, rs: (go.wait(5), [Word(0, 1, f)])[1]
    try:
        x = live.Listener(lambda wall, words: got.append(words[0].text))
        for n in range(10):
            x.add({"file": n, "dur": 10, "wall_start": 0})
        go.set()
        until = time.time() + 5
        while len(got) < 10 - x.left_out and time.time() < until:
            time.sleep(0.01)
        x.stop()
        x.thread.join(5)
    finally:
        pipeline._transcript = was
    assert x.left_out >= 5 and len(got) == 10 - x.left_out and not x.thread.is_alive()


def test_the_disk_does_not_fill(stream, monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "live_max_waiting", 2)
    store, job_id = get_store(), stream.begin(pick_first=True)
    folder = settings.live_dir / job_id
    folder.mkdir(parents=True)

    def moment(score, status="waiting"):
        f = folder / f"m{score}.mp4"
        f.write_bytes(b"x")
        return store.create("moment", status, parent_id=job_id, raw_path=str(f), start_s=0, end_s=9, score=score, meta={"length_s": 9})
    a, b, c = moment(3), moment(1), moment(2)
    live.make_room(job_id, settings.live_max_waiting)
    assert [store.get(x)["status"] for x in (a, b, c)] == ["waiting", "dropped", "waiting"] and not (folder / "m1.mp4").exists()
    used, done = moment(7, "made"), moment(8, "made")
    for m, status in ((used, "awaiting_approval"), (done, "published")):
        store.create("clip", status, parent_id=job_id, raw_path=store.get(m)["raw_path"])
    (folder / "buf_001.mp4").write_bytes(b"x")  # left by a crash
    stream.clock.now = time.time()
    live.tidy()
    assert {f.name for f in folder.iterdir()} == {"m3.mp4", "m2.mp4", "m7.mp4", "m8.mp4"}
    stream.clock.now += 8 * 86400
    live.tidy()
    assert {f.name for f in folder.iterdir()} == {"m7.mp4"}  # its clip can still be changed
    # A nearly full disk: watching goes on, nothing is saved
    monkeypatch.setattr(live.shutil, "disk_usage", lambda p: SimpleNamespace(free=1e9))
    stream.connections, stream.loud, stream.still_live = [(20, "end")], {10}, False
    other = stream.begin()
    assert live.watch(other) == [] and "nearly full" in state(other)[1]["events"][1]["text"]


def test_lists_stay_short(stream):
    stream.connections, stream.still_live = [(400, "end")], False
    job_id = stream.begin()
    live.watch(job_id)
    s = state(job_id)[1]
    assert len(s["levels"]) == live.LEVELS and s["buffer"]["held_s"] <= s["buffer"]["keep_s"] == 300


@pytest.mark.parametrize("answer, ended", [((200, "#EXTM3U\n#EXT-X-ENDLIST"), True), ((200, "#EXTM3U\nseg1.ts"), False), ((404, ""), True),
                                           ((503, ""), False), (httpx.ConnectError("no"), False)])
def test_is_a_playlist_over(monkeypatch, answer, ended):
    def get(url, **kw):
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer[0], text=answer[1])
    monkeypatch.setattr(httpx, "get", get)
    assert ingest.playlist_ended("https://x/live.m3u8") is ended


def test_only_whole_chat_lines_are_read(tmp_path, monkeypatch):
    """yt-dlp keeps the piece it is loading next to the file, and that one is not made of chat lines."""
    line = {"replayChatItemAction": {"actions": [{"addChatItemAction": {"item": {"liveChatTextMessageRenderer": {
        "message": {"runs": [{"text": "clip it"}]}, "timestampUsec": str(int(time.time() * 1e6))}}}}]}}
    chat = moments.YouTubeChat("https://youtu.be/x", tmp_path)

    class Reader:
        returncode, stderr = 0, None

        def __init__(self, *a, **k):
            (tmp_path / "chat.live_chat.json.part").write_text(json.dumps(line) + '\n"text"\n')
            (tmp_path / "chat.live_chat.json.part-Frag5").write_text(json.dumps(line) + "\n")

        def poll(self):
            return 0
    monkeypatch.setattr(moments.subprocess, "Popen", Reader)
    chat.run()
    assert len(chat.messages) == 1


def test_a_channels_live_address_leads_to_its_stream(monkeypatch):
    import yt_dlp
    answers = {"https://youtube.test/@a/live": {"_type": "url", "url": "https://youtube.test/watch?v=1"},
               "https://youtube.test/watch?v=1": {"title": "On air", "live_status": "is_live"}}
    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", lambda self, url, **k: answers[url])
    assert ingest.probe_url("https://youtube.test/@a/live")["title"] == "On air"
