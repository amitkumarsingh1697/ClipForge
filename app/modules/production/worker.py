"""Runs jobs, one at a time:  python -m app.modules.production.worker

Start as many of these as the machine has room for. They need no other coordination, and no separate scheduler: each
one also does the housekeeping now and then.

With --live it watches live streams instead, one at a time. They are only needed where VIDEO_LINKS is on.
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time

from app.config import get_settings
from app.core import storage
from app.core.running import hide_memory, report_running
from app.modules import all_models  # noqa: F401  SQLAlchemy needs every table that another one refers to
from app.modules.content import service as content
from app.modules.production import files, jobs, run
from app.modules.uploads import service as uploads
from app.utils.logs import setup_logging

log = logging.getLogger(__name__)
POLL_S, BEAT_S, HOUSEKEEPING_S = 1.0, 15.0, 30.0


class Worker:
    def __init__(self, live: bool = False) -> None:
        self.live = live
        self.name = f"{socket.gethostname()}:{os.getpid()}"
        self.stopping = threading.Event()
        self._cleaned = 0.0

    # ---- one job
    def _kill(self, p: subprocess.Popen) -> None:
        try:
            os.killpg(p.pid, signal.SIGKILL)  # the job and every ffmpeg it started
        except ProcessLookupError:
            pass
        p.wait()

    def _watch(self, lease: jobs.Lease, p: subprocess.Popen) -> str:
        """'ended', or why the job was stopped: 'cancel', 'lost', 'timeout', 'shutdown'."""
        limits = get_settings()
        deadline = time.monotonic() + (limits.live_max_hours * 3600 + 3600 if self.live else limits.job_timeout_min * 60)
        beat = extended = time.monotonic()
        while True:
            try:
                p.wait(timeout=0.5)
                return "ended"
            except subprocess.TimeoutExpired:
                pass
            now = time.monotonic()
            why = "shutdown" if self.stopping.is_set() else "timeout" if now > deadline else None
            if not why and now - beat >= BEAT_S:
                beat = now
                try:
                    state = jobs.heartbeat(lease)
                    why, extended = (None if state == "ok" else state), now
                except Exception as e:  # the database is away for a moment
                    log.warning("heartbeat failed: %s", type(e).__name__)
                    if now - extended > jobs.LEASE_S:
                        why = "lost"
            if why:
                self._kill(p)
                return why

    def work(self, lease: jobs.Lease) -> None:
        log.info("job %s started", lease.job_id)
        t = time.monotonic()
        p = subprocess.Popen([sys.executable, "-m", run.__name__, str(lease.org_id), str(lease.job_id),
                              str(lease.token)], start_new_session=True)
        try:
            why = self._watch(lease, p)
            log.info("job %s: %s after %.0f s, exit code %s", lease.job_id, why, time.monotonic() - t, p.returncode)
            if why == "cancel":
                jobs.cancelled(lease)
            elif why == "shutdown":
                jobs.give_back(lease, counts=False)
            elif why == "timeout" or why == "ended" and p.returncode not in (run.FINISHED, run.LOST):
                jobs.give_back(lease)
        except jobs.LeaseLost:
            pass
        finally:
            if p.poll() is None:
                self._kill(p)
            files.remove_scratch(lease.token)

    # ---- all the time
    def housekeeping(self) -> None:
        if time.monotonic() - self._cleaned < HOUSEKEEPING_S and self._cleaned:
            return
        self._cleaned = time.monotonic()
        jobs.recover()
        files.remove_leftovers()
        if storage.configured():
            uploads.remove_expired()
            content.expire_sources()
            jobs.remove_unused_files()

    def forever(self) -> None:
        beat = report_running(self.name, "live" if self.live else "worker", self.stopping)
        log.info("worker %s is ready", self.name)
        while not self.stopping.is_set():
            try:
                self.housekeeping()
                lease = jobs.claim(self.name, self.live)
                if lease:
                    self.work(lease)
                    continue
            except Exception:  # the database or storage is away: the lease brings the job back
                log.exception("worker problem; trying again")
                self.stopping.wait(5)
            self.stopping.wait(POLL_S)
        beat.join(5)
        log.info("worker %s stopped", self.name)


def main() -> None:
    hide_memory()
    setup_logging(get_settings().log_format)
    jobs.recover()  # also stops the start when the database login is missing or unsafe
    worker = Worker("--live" in sys.argv[1:])
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: worker.stopping.set())
    worker.forever()


if __name__ == "__main__":
    main()
