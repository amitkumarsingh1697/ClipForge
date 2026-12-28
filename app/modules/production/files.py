"""Files on the worker's own disk: one scratch folder per attempt, and the source videos in use.

Several clips are cut from one source, so a downloaded source is kept for the next job, up to a limit.
"""
from __future__ import annotations

import os
import shutil
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from app.config import get_settings
from app.core import storage
from app.utils.media import MediaError, run

# Containers whose content decides the format. Playlists and scripts that ffmpeg would also open, and that can point to
# other files or addresses, are not on the list, whatever the file is called.
FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"


def scratch(token: uuid.UUID) -> Path:
    return get_settings().work_dir / "jobs" / str(token)


def remove_scratch(token: uuid.UUID) -> None:
    shutil.rmtree(scratch(token), ignore_errors=True)


def remove_leftovers(max_age_s: float = 24 * 3600) -> None:
    """Folders of workers that were killed."""
    jobs = get_settings().work_dir / "jobs"
    for d in jobs.iterdir() if jobs.is_dir() else ():
        if time.time() - d.stat().st_mtime > max_age_s:
            shutil.rmtree(d, ignore_errors=True)


def _make_room(cache: Path, needed: int) -> None:
    limit = get_settings().source_cache_gb * 1024 ** 3
    files = sorted((p.stat().st_mtime, p.stat().st_size, p) for p in cache.glob("*") if p.suffix != ".part")
    total = sum(size for _, size, _ in files) + needed
    for _, size, p in files:  # the one not used for the longest time first
        # A running job has its own link to the file, so removing it here takes nothing away from that job
        if total <= limit:
            break
        p.unlink(missing_ok=True)
        total -= size


def source(key: str, size: int, folder: Path, get: Callable[[str, Path], None] | None = None) -> Path:
    """The source video as a file in `folder`. `get` brings it when this computer doesn't have it."""
    cache = get_settings().work_dir / "sources"
    kept = cache / Path(key).name  # keys end with a random id
    mine = folder / Path(key).name
    if not (kept.is_file() and kept.stat().st_size == size):
        _make_room(cache, size)
        part = kept.with_name(f"{uuid.uuid4().hex}.part")
        try:
            part.parent.mkdir(parents=True, exist_ok=True)
            (get or storage.fetch)(key, part)
            part.replace(kept)
        finally:
            part.unlink(missing_ok=True)
    os.utime(kept)
    try:
        os.link(kept, mine)
    except FileNotFoundError:  # another worker made room at this moment
        storage.fetch(key, mine)
    return mine


def check_video(path: Path) -> None:
    """Refuse anything that isn't really a video file, before other programs open it."""
    try:
        run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-format_whitelist", FORMATS, "-show_entries",
             "format=format_name", path], timeout=120)
    except MediaError as e:
        if "timed out" in str(e):
            raise
        raise MediaError("this file has no video stream") from e
