"""Where the picture is cut, moment by moment: it stays on whoever is speaking.

A clip that is narrower than its video shows a part of the width. A path says which part:
`[[t, place], ...]`, with t in seconds of the clip and place from 0 (left edge) to 1 (right edge).
Between two points the picture glides. Two points at the same time are a jump, as an editor would cut.

How it is found:
  1. Faces, seen from the front and from the side, six times a second. They are followed from picture to picture,
     and a scene change starts afresh: the person on the left is somebody else then.
  2. If everybody fits, everybody is shown.
  3. If not, the one whose mouth moves while words are spoken. Movement of the whole head counts against it.
  4. The picture stays still while a face stays near the middle of it. Nothing looks more like a machine than a
     picture that trembles along with a head.
Small faces, such as a player's camera over a game, don't lead the picture. Without a face that does, the picture
stands still, where `video_editor.find_crop_x` puts it.
"""
from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from bisect import bisect_right
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.utils.media import MediaInfo

log = logging.getLogger(__name__)

Path_ = list[list[float]]  # [[t, place], ...]
FPS = 6
WIDTH = 640  # pictures are looked at this small
LEADS = 0.12  # a face leads the picture from this share of its height
HOLD_S = 1.2  # nobody gets the picture for less
LOUDER = 1.5  # how much more another mouth must move to take it over
STILL = 0.12  # of the clip's width: how far a face may go from the middle before the picture follows
GLIDE_S = 0.7
MOST_POINTS = 600


@dataclass
class Face:
    x: float  # the middle of the face
    y: float
    w: float


@dataclass
class Person:
    seen: dict[int, Face] = field(default_factory=dict)  # by number of the picture
    mouth: np.ndarray | None = None

    @property
    def last(self) -> Face:
        return self.seen[max(self.seen)]

    def places(self, a: int, b: int) -> np.ndarray:
        """The middle of the face in every picture from a to b, also where it was not found."""
        ks = sorted(self.seen)
        return np.interp(np.arange(a, b), ks, [self.seen[k].x for k in ks])


@lru_cache(maxsize=1)
def _detectors() -> tuple:
    try:
        import cv2

        found = [cv2.CascadeClassifier(cv2.data.haarcascades + f"haarcascade_{name}.xml")
                 for name in ("frontalface_default", "profileface")]
        return tuple(d for d in found if not d.empty())
    except Exception:  # no cascade files in this OpenCV build
        return ()


def _look(src: Path, start: float, duration: float, info: MediaInfo) -> tuple[np.ndarray, list[float]]:
    """Small grey pictures, and when the scene changes (to the exact picture of the original)."""
    h = max(2, round(WIDTH * info.height / info.width / 2) * 2)
    with tempfile.TemporaryFile("w+") as notes:
        p = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-v", "info", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
             "-i", str(src), "-an", "-vf", f"scale={WIDTH}:{h}:flags=area,scdet=t=10,fps={FPS},format=gray",
             "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=notes, timeout=max(120.0, duration * 4))
        notes.seek(0)
        said = notes.read()
    if p.returncode != 0:
        raise RuntimeError(f"the pictures can't be read: {said[-300:]}")
    n = len(p.stdout) // (WIDTH * h)
    cuts = [float(t) for t in re.findall(r"lavfi\.scd\.time: ?([\d.]+)", said)]
    return np.frombuffer(p.stdout, np.uint8, n * WIDTH * h).reshape(n, h, WIDTH), [t for t in cuts if 0.1 < t < duration - 0.1]


def _faces(picture: np.ndarray) -> list[Face]:
    h, w = picture.shape
    small = max(20, int(h * LEADS * 0.8))
    boxes: list[tuple[float, float, float]] = []
    for i, d in enumerate(_detectors()):
        for mirrored in ((False, True) if i else (False,)):  # the side view only knows faces that look to the left
            for x, y, fw, _fh in d.detectMultiScale(picture[:, ::-1] if mirrored else picture, scaleFactor=1.12,
                                                    minNeighbors=6, minSize=(small, small)):
                boxes.append((float(w - x - fw if mirrored else x), float(y), float(fw)))
    out: list[Face] = []
    for x, y, fw in boxes:  # the front view comes first and wins
        face = Face(x + fw / 2, y + fw / 2, fw)
        if all(abs(face.x - o.x) > 0.6 * max(fw, o.w) or abs(face.y - o.y) > 0.6 * max(fw, o.w) for o in out):
            out.append(face)
    return out


def _people(found: list[list[Face]], first: int) -> list[Person]:
    """Faces of one scene, joined to people. Who is hardly ever seen is a mistake of the detector."""
    people: list[Person] = []
    for k, faces in enumerate(found, first):
        free = [p for p in people if k - max(p.seen) <= 3 * FPS]
        for f in sorted(faces, key=lambda f: -f.w):
            near = [p for p in free if abs(p.last.x - f.x) < 0.8 * f.w and abs(p.last.y - f.y) < 0.8 * f.w
                    and 0.55 < p.last.w / f.w < 1.8]
            if near:
                p = min(near, key=lambda p: abs(p.last.x - f.x) + abs(p.last.y - f.y))
                free.remove(p)
            else:
                people.append(p := Person())
            p.seen[k] = f
    return [p for p in people if len(p.seen) >= max(2, 0.25 * len(found))]


def _mouth(p: Person, pictures: np.ndarray, a: int, b: int) -> np.ndarray:
    """How much the mouth moves in every picture, less how much the eyes and forehead do."""
    ks = sorted(p.seen)
    grid = np.arange(a, b)
    x, y, w = (np.interp(grid, ks, [getattr(p.seen[k], name) for k in ks]) for name in ("x", "y", "w"))
    out = np.zeros(b - a)
    high, wide = pictures.shape[1:]
    for i in range(1, b - a):
        fw = w[i]
        left, right = int(max(0, x[i] - 0.28 * fw)), int(min(wide, x[i] + 0.28 * fw))
        rows = [int(np.clip(y[i] + part * fw, 0, high)) for part in (-0.35, 0.0, 0.16, 0.5)]
        if right - left < 4 or rows[1] - rows[0] < 3 or rows[3] - rows[2] < 3:
            continue
        now, before = (pictures[a + i - d, :, left:right].astype(np.float32) for d in (0, 1))
        change = np.abs(now - before)
        out[i] = max(0.0, float(change[rows[2]:rows[3]].mean()) - float(change[rows[0]:rows[1]].mean()))
    return out


def _speaker(people: list[Person], spoken: np.ndarray) -> list[int]:
    """Whose picture it is, for every picture of the scene."""
    smooth = np.ones(FPS + 1) / (FPS + 1)
    moves = np.array([np.convolve(p.mouth * spoken, smooth, mode="same") for p in people])
    size = np.array([np.median([f.w for f in p.seen.values()]) for p in people])
    lead = int(np.argmax(moves.sum(axis=1))) if moves.sum() > 0 else int(np.argmax(size))
    hold = int(HOLD_S * FPS)
    who = []
    at = lead
    # The first words decide who opens the scene
    opening = moves[:, : 2 * hold].sum(axis=1)
    if opening.max() > LOUDER * max(1e-6, opening[at]):
        at = int(np.argmax(opening))
    since = -hold
    for k in range(moves.shape[1]):
        coming = moves[:, k: k + hold].mean(axis=1)
        best = int(np.argmax(coming))
        if best != at and k - since >= hold and coming[best] > 0.4 and coming[best] > LOUDER * coming[at] \
                and moves[best, k] >= moves[at, k]:  # not before the other one is done
            at, since = best, k
        who.append(at)
    return who


def _steady(wanted: np.ndarray, width: float, t0: float) -> Path_:
    """Follows places (0 to 640 wide) without trembling. Returns points in the same places."""
    still = STILL * width
    k = np.ones(3) / 3
    calm = np.convolve(np.pad(wanted, 1, mode="edge"), k, mode="valid")
    at = float(np.median(calm[: FPS]))
    path: Path_ = [[t0, at]]
    i = 0
    while i < len(calm):
        if abs(calm[i] - at) > still:
            to = float(np.median(calm[i: i + FPS]))  # where it is going, not where it is now
            t = t0 + i / FPS
            path += [[max(t - GLIDE_S / 2, path[-1][0]), at], [t + GLIDE_S / 2, to]]
            at = to
            i += max(1, int(GLIDE_S * FPS))
        else:
            i += 1
    return path


def find(src: Path, start: float, duration: float, info: MediaInfo, share: float,
         words: list | None = None, otherwise: float = 0.5) -> tuple[Path_, int]:
    """The path for a clip that shows `share` of the width, and how many people it follows at most in one scene.
    `words` have .start and .end in seconds of the clip. `otherwise` is the place without a face to follow."""
    alone: Path_ = [[0.0, otherwise]]
    if not _detectors():
        return alone, 0
    pictures, cuts = _look(src, start, duration, info)
    if len(pictures) < 2:
        return alone, 0
    found = [_faces(p) for p in pictures]
    spoken = np.ones(len(pictures))
    if words:
        spoken[:] = 0
        for w in words:
            spoken[max(0, int((w.start - 0.1) * FPS)): int((w.end + 0.2) * FPS) + 1] = 1
    clip_w = share * WIDTH
    room = WIDTH - clip_w
    edges = [0.0, *cuts, duration]
    path: Path_ = []
    most = 0

    def add(points: Path_) -> None:
        """Another scene or person starts: a jump, unless it is the same place."""
        points = [[t, float(np.clip((x - clip_w / 2) / room, 0, 1))] for t, x in points]
        if path:
            path.append([points[0][0], path[-1][1]])
        path.extend(points)

    for t0, t1 in zip(edges, edges[1:], strict=False):
        a, b = int(np.ceil(t0 * FPS)), min(len(pictures), int(np.ceil(t1 * FPS)))
        people = [p for p in _people(found[a:b], a) if np.median([f.w for f in p.seen.values()]) >= LEADS * pictures.shape[1]]
        if b - a < 1 or not people:
            add([[t0, clip_w / 2 + otherwise * room]])
            continue
        most = max(most, len(people))
        places = np.array([p.places(a, b) for p in people])
        half = np.array([[np.median([f.w for f in p.seen.values()]) * 0.65] for p in people])
        left, right = (places - half).min(axis=0), (places + half).max(axis=0)
        if np.percentile(right - left, 90) <= clip_w:
            add(_steady((left + right) / 2, clip_w, t0))
            continue
        for p in people:
            p.mouth = _mouth(p, pictures, a, b)
        who = _speaker(people, spoken[a:b])
        k = 0
        while k < len(who):
            end = next((j for j in range(k, len(who)) if who[j] != who[k]), len(who))
            add(_steady(places[who[k]][k:end], clip_w, t0 if k == 0 else (a + k) / FPS))
            k = end
    return tidy(path), most


def tidy(path: Path_) -> Path_:
    """Rounded, in order, and without points that change nothing."""
    out: Path_ = []
    last = 0.0
    for t, x in path[:MOST_POINTS]:
        last = max(last, t)
        point = [round(last, 3), round(x, 4)]
        if len(out) >= 2 and out[-1][1] == out[-2][1] == point[1]:
            out[-1] = point
        elif not out or out[-1] != point:
            out.append(point)
    if len(out) > 1 and out[-1][1] == out[-2][1]:
        out.pop()
    return out or [[0.0, 0.5]]


def place(path: Path_, t: float) -> float:
    """Where the picture is at a moment of the clip."""
    i = bisect_right(path, t, key=lambda p: p[0])
    if i == 0:
        return path[0][1]
    if i == len(path):
        return path[-1][1]
    (t0, a), (t1, b) = path[i - 1], path[i]
    s = (t - t0) / (t1 - t0)
    return a + (b - a) * s * s * (3 - 2 * s)  # starts and stops softly


def corrected(path: Path_, moves: list[dict], start: float, duration: float) -> Path_:
    """The path with what a person chose. `moves` are {at_s, crop} in seconds of the original: from there on the picture
    stays at `crop`, or follows by itself again when that is null."""
    moves = sorted(moves, key=lambda m: m["at_s"])
    edges = [max(0.0, m["at_s"] - start) for m in moves] + [duration]
    out: Path_ = []

    def piece(t0: float, t1: float, crop: float | None) -> None:
        if t1 <= t0:
            return
        inner = [[t0, crop], [t1, crop]] if crop is not None else \
            [[t0, place(path, t0)], *[p for p in path if t0 < p[0] < t1], [t1, place(path, t1 - 1e-6)]]
        out.extend([list(p) for p in inner])

    piece(0.0, min(edges[0], duration), None)
    for m, t0, t1 in zip(moves, edges, edges[1:], strict=False):
        piece(t0, min(t1, duration), m["crop"])
    return tidy(out)


def commands(path: Path_, spans: list, room: int, fps: int = 30) -> tuple[int, str]:
    """The first position in pixels, and what ffmpeg's `sendcmd` must tell the filter `crop@follow` at which second of
    the finished clip. Spans are played in their order, some of them twice or slowly, so the picture goes with them."""
    lines, now, first, acc, n = [], None, 0, 0.0, 0
    for sp in spans:
        a, b, speed = sp[0], sp[1], (sp[2] if len(sp) > 2 and sp[2] else 1.0)
        end = acc + (b - a) / speed
        while n / fps < end - 1e-6:
            x = int(place(path, min(b, a + (n / fps - acc) * speed)) * room) // 2 * 2
            if now is None:
                first = x
            elif x != now:
                lines.append(f"{max(0.0, (n - 0.5) / fps):.4f} crop@follow x {x};")
            now, n = x, n + 1
        acc = end
    return first, "\n".join(lines)
