"""P-2: the picture stays on whoever speaks, holds still otherwise, and goes where a person puts it."""
from types import SimpleNamespace

import numpy as np
import pytest

from app.services import reframe, video_editor
from app.services.reframe import FPS, Face
from app.utils.media import MediaInfo, probe, run

WIDE = MediaInfo(duration=60, width=1280, height=720, has_audio=True, fps=30)
SHARE = video_editor.crop_width(WIDE) / WIDE.width


def centre(at):
    """The place for a clip that has this spot (0 to 640) in its middle."""
    return float(np.clip((at / 640 - SHARE / 2) / (1 - SHARE), 0, 1))


@pytest.fixture
def scene(monkeypatch):
    """scene(seconds, faces(t) -> [(x, width, talks)], cuts): pictures with noise where a mouth moves."""
    def make(seconds, faces, cuts=()):
        rng = np.random.default_rng(3)
        n = seconds * FPS
        pictures = np.full((n, 360, 640), 90, np.uint8)
        found = []
        for k in range(n):
            found.append([])
            for x, w, talks in faces(k / FPS):
                found[-1].append(Face(x, 150.0, w))
                if talks:
                    a, b = int(150 + 0.2 * w), int(150 + 0.45 * w)
                    pictures[k, a:b, int(x - 0.25 * w): int(x + 0.25 * w)] = rng.integers(40, 160)
        todo = iter(found)
        monkeypatch.setattr(reframe, "_look", lambda *a: (pictures, list(cuts)))
        monkeypatch.setattr(reframe, "_faces", lambda picture: next(todo))
        return lambda **more: reframe.find(None, 0, seconds, WIDE, SHARE, **more)
    return make


def test_it_goes_to_whoever_speaks(scene):
    path, people = scene(12, lambda t: [(110, 90, t < 5), (530, 90, t >= 5)])()
    assert people == 2 and path[0] == [0.0, pytest.approx(centre(110), abs=0.01)]
    assert reframe.place(path, 4) == pytest.approx(centre(110), abs=0.01)
    assert reframe.place(path, 6) == pytest.approx(centre(530), abs=0.01)
    jump = [t for (t, a), (u, b) in zip(path, path[1:], strict=False) if t == u and a != b]
    assert len(jump) == 1 and abs(jump[0] - 5) < 0.5  # one cut, no pan across the table


def test_a_mouth_that_moves_while_nobody_speaks_changes_nothing(scene):
    words = [SimpleNamespace(start=0.0, end=5.0)]
    path, _ = scene(12, lambda t: [(110, 90, t < 5), (530, 90, t >= 6)])(words=words)
    assert len(path) == 1


def test_everybody_is_shown_when_they_fit(scene):
    path, people = scene(6, lambda t: [(300, 60, t < 3), (380, 60, t >= 3)])()
    assert people == 2 and path == [[0.0, pytest.approx(centre(340), abs=0.01)]]


def test_it_holds_still_until_somebody_leaves(scene):
    nods, _ = scene(8, lambda t: [(300 + 8 * np.sin(t * 5), 90, True)])()
    assert len(nods) == 1
    walks, _ = scene(10, lambda t: [(200 + 240 * np.clip((t - 4) / 2, 0, 1), 90, True)])()
    places = [reframe.place(walks, t) for t in np.arange(0, 10, 0.05)]
    assert places[0] == pytest.approx(centre(200), abs=0.02) and places[-1] == pytest.approx(centre(440), abs=0.08)
    assert max(np.diff(places)) < 0.06 and min(np.diff(places)) >= 0  # it glides, and never back


def test_scenes_and_small_faces(scene):
    # Another camera at second 4; from second 8 on a game with the player in a corner
    path, people = scene(12, lambda t: [(150, 90, True)] if t < 4 else [(500, 90, True)] if t < 8 else [(40, 30, True)],
                         cuts=[4.02, 8.02])(otherwise=0.42)
    assert people == 1
    assert [reframe.place(path, t) for t in (4.0, 4.05, 7.9, 8.1)] == \
        [pytest.approx(x, abs=0.02) for x in (centre(150), centre(500), centre(500), 0.42)]
    nobody, people = scene(4, lambda t: [])(otherwise=0.3)
    assert (nobody, people) == ([[0.0, 0.3]], 0)


def test_what_a_person_chose_wins():
    path = [[0.0, 0.2], [5.0, 0.2], [5.0, 0.8]]
    moves = [{"at_s": 104.0, "crop": 0.5}, {"at_s": 108.0, "crop": None}]
    found = reframe.corrected(path, moves, 100.0, 10.0)
    assert [reframe.place(found, t) for t in (1, 3.9, 4.1, 7.9, 8.1, 9.9)] == [0.2, 0.2, 0.5, 0.5, 0.8, 0.8]
    # Moves from before the start still count, those after the end don't
    assert reframe.corrected(path, [{"at_s": 90.0, "crop": 0.1}, {"at_s": 200.0, "crop": 0.9}], 100.0, 10.0) == [[0.0, 0.1]]


def test_the_crop_goes_with_cuts_and_replays():
    path = [[0.0, 0.0], [2.0, 0.0], [2.0, 1.0]]
    first, text = reframe.commands(path, [(3.0, 4.0, 1.0), (0.0, 1.0), (1.5, 2.5, 0.5)], 800)
    moves = [(float(line.split()[0]), int(line.split()[3].rstrip(";"))) for line in text.splitlines()]
    assert first == 800 and [x for _, x in moves] == [0, 800]
    assert [t for t, _ in moves] == [pytest.approx(1.0, abs=0.04), pytest.approx(3.0, abs=0.04)]


def test_the_rendered_picture_moves(tmp_path):
    """Left half red, right half blue: the clip starts in the red and jumps into the blue."""
    src, dst = tmp_path / "a b.mp4", tmp_path / "out.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x360:d=2:r=30", "-f", "lavfi", "-i",
         "color=blue:s=320x360:d=2:r=30", "-filter_complex", "hstack", "-pix_fmt", "yuv420p", src])
    video_editor.render_clip(src, dst, 0, 2, out_w=180, out_h=320, crop_path=[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]])
    import cv2
    cap = cv2.VideoCapture(str(dst))
    colours = []
    while (got := cap.read())[0]:
        b, _g, r = got[1][160, 90]
        colours.append("red" if r > b else "blue")
    assert abs(probe(dst).duration - 2) < 0.1 and not list(tmp_path.glob("*_crop.txt"))
    assert colours[:30] == ["red"] * 30 and colours[31:] == ["blue"] * len(colours[31:])


def test_the_detector_finds_nothing_in_an_empty_picture():
    assert reframe._detectors() and reframe._faces(np.full((360, 640), 90, np.uint8)) == []
