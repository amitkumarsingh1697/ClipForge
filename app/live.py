"""Live Studio: watch a stream, save its moments, and go on after an interruption.

Only the last LIVE_BUFFER_S seconds of a stream are on disk (moments.RollingBuffer). Live chat (YouTube, Twitch) is
watched for spikes: sudden speed-ups, floods of "LMAO", "💀" or "clip it". Without readable chat, a piece much louder or
busier than the ones before it is the spike. A person can mark a moment too, and words to listen for work when the stream
is transcribed. The window around each spike becomes a moment: a clip at once, or a candidate that waits for a person.

What the page shows is in the job's meta["live"], written every few seconds with fixed limits on every list, so that it
is also the state to go on from. A lost connection is tried again; after a restart of the app `go_on` continues. What was
missed in between is a gap in the timeline, never hidden.
"""
from __future__ import annotations

import collections
import logging
import queue
import shutil
import statistics
import threading
import time
from pathlib import Path

from app import pipeline
from app.config import get_settings
from app.engine.context import carry
from app.services import highlight_ai, ingest, moments, rights
from app.utils import progress, runtime_settings
from app.utils.job_store import get_store
from app.utils.media import probe

log = logging.getLogger(__name__)

STAGES = [
    ("connect", "Connect to the stream"),
    ("watch", "Watch chat & audio for spikes (only the last few minutes are kept)"),
    ("clips", "Save the moments as clips"),
]
ENDED = ("was_live", "not_live", "post_live")
LEVELS, EVENTS, LINES = 600, 100, 80  # how much of each the page gets
MARGIN_S = 15  # more around a moment that a person will cut
SHORTEST_S, LONGEST_S = 3, 180
WAITS = (3, 5, 10, 20, 30, 60)  # seconds between tries to connect again


class Lost(Exception):
    """The connection is gone and the stream may go on."""


def overlap(a: float, b: float, c: float, d: float) -> float:
    return max(0.0, min(b, d) - max(a, c)) / max(1e-6, min(b - a, d - c))


class Listener:
    """Writes down what is said, on its own thread. When the computer is too slow, pieces are left out."""

    def __init__(self, heard) -> None:
        self.todo: queue.Queue = queue.Queue(maxsize=4)
        self.heard, self.left_out, self.error = heard, 0, None
        self.thread = threading.Thread(target=carry(self._run), daemon=True)
        self.thread.start()

    def add(self, seg: dict) -> None:
        try:
            self.todo.put_nowait(seg)
        except queue.Full:
            self.left_out += 1

    def _run(self) -> None:
        while (seg := self.todo.get()) is not None:
            try:
                words = pipeline._transcript(seg["file"], 0, seg["dur"], runtime_settings.load())
                if words:
                    self.heard(seg["wall_start"], words)
            except Exception as e:  # a transcript is an extra, never a reason to stop watching
                self.error = str(e)[:200]
                log.warning("live transcript: %s", e)

    def stop(self) -> None:
        while True:  # what still waits is not needed any more
            try:
                self.todo.get_nowait()
            except queue.Empty:
                break
        self.todo.put(None)


class Watch:
    def __init__(self, job_id: str, realtime_input: bool = False):
        self.s, self.store = get_settings(), get_store()
        self.id, self.realtime = job_id, realtime_input
        self.job = self.store.get(job_id)
        self.opts = pipeline.job_options(self.job)
        self.clip_s = float(self.opts["clip_seconds"])
        self.pick_first = bool(self.opts.get("pick_first"))
        self.out = self.s.live_dir / job_id
        self.step = progress.Stepper(job_id)
        # A moment is saved a little after it happened, so the buffer must hold at least one clip plus that delay.
        self.keep_s = max(self.s.live_buffer_s, int(self.clip_s) + 60 + (MARGIN_S if self.pick_first else 0))
        self.kept = f"{self.keep_s // 60} min" if self.keep_s >= 120 else f"{self.keep_s} s"
        self.info: dict = {}
        self.buf = self.chat = self.listener = None
        self.clip_ids = [c["id"] for c in self.store.children(job_id)]
        self.saved_n = len(self.store.moments(job_id))

        before = self.job["meta"].get("live") or {}
        self.before = before
        self.began: float | None = before.get("began")  # the wall clock at the stream's first piece
        self.watched = float(before.get("watched_s") or 0)
        if self.watched >= self.s.live_max_hours * 3600 - 60:
            self.watched = 0.0  # started again after the full time
        self.gaps: list[dict] = list(before.get("gaps") or [])
        self.events: collections.deque = collections.deque(before.get("events") or [], maxlen=EVENTS)
        self.lines: collections.deque = collections.deque(before.get("lines") or [], maxlen=LINES)
        self.history: collections.deque = collections.deque(before.get("normal") or [], maxlen=10)
        self.lag, self.lag_from = float(before.get("chat_lag_s") or self.s.live_chat_lag_s), "default"
        self.levels: collections.deque = collections.deque(maxlen=LEVELS)  # (wall second, loudness)
        self.lifts: collections.deque = collections.deque(maxlen=60)  # (wall start, wall end, loudness vs recent)
        self.pending: list[tuple[float, float, str, float]] = []  # waiting until the stream is past their end
        self.saved: collections.deque = collections.deque(maxlen=200)
        self.lock = threading.Lock()  # the listener adds lines and moments
        self.mark = float((self.job["meta"].get("mark") or {}).get("at") or 0)
        self.last_piece = time.time()
        self.last_lag = 0.0
        self.lost_at: float | None = None  # since when the stream is gone, over all tries to connect again
        self.tries = 0

    # ------------------------------------------------ what the page sees
    def at(self, wall: float) -> float:
        return round(wall - (self.began or time.time()), 1)

    def event(self, kind: str, text: str, wall: float | None = None) -> None:
        with self.lock:
            self.events.append({"at": self.at(wall or time.time()), "kind": kind, "text": text[:200]})

    def write(self, state: str) -> None:
        now = time.time()
        segs = [x for x in (self.buf.segments if self.buf else ()) if x["file"].exists()]
        chat = self.chat
        with self.lock:
            events, lines = list(self.events), list(self.lines)
        self.store.update(self.id, meta={"live": {
            "state": state, "began": self.began, "seen_at": now, "gone_at": None if self.buf else self.gone_at, "watched_s": round(self.watched + (self.buf.total_s if self.buf else 0), 1),
            "buffer": {"held_s": round(sum(x["dur"] for x in segs), 1), "keep_s": self.keep_s,
                       "bytes": sum(x["file"].stat().st_size for x in segs), "last_piece_s": round(now - self.last_piece, 1)},
            "gaps": self.gaps[-50:], "missed_s": round(sum(g["s"] for g in self.gaps), 1),
            "chat": chat and {"name": chat.name, "error": chat.error, "messages": len(chat.messages),
                              "per_min": round(self.det.last_rate * 60), "normal_per_min": round(self.det.baseline * 60)},
            "chat_lag_s": self.lag, "normal": list(self.history),
            "levels": [[self.at(t), round(v, 4)] for t, v in self.levels], "events": events, "lines": lines,
            "transcript": self.listener and {"left_out": self.listener.left_out, "error": self.listener.error},
            "disk_free": shutil.disk_usage(self.s.live_dir).free}})

    # ------------------------------------------------ moments
    def add(self, a: float, b: float, reason: str, score: float) -> bool:
        """Queue a window. One moment noticed twice, by sound and chat, is one moment."""
        with self.lock:
            if any(overlap(a, b, c, d) > 0.5 for c, d in self.saved):
                return False
            for i, (c, d, r, sc) in enumerate(self.pending):
                if overlap(a, b, c, d) > 0.5:
                    self.pending[i] = (min(a, c), max(b, d), r if reason in r else f"{r} + {reason}", max(sc, score) + 0.25)
                    return True
            self.pending.append((a, b, reason, score))
            return True

    def save(self, a: float, b: float, reason: str, score: float) -> None:
        self.saved.append((a, b))
        if shutil.disk_usage(self.s.live_dir).free < self.s.live_min_free_gb * 1e9:
            self.event("problem", f"Not saved, because the disk is nearly full: {reason}", a)
            return
        extra = MARGIN_S if self.pick_first else 0
        self.saved_n += 1
        got = self.buf.save_window(a - extra, b + extra, self.out / f"moment_{self.saved_n:03d}.mp4")
        if not got:
            return
        file, start, end = got
        try:
            h = highlight_ai.find_highlights(file, self.s.temp_dir, target_s=self.clip_s, min_s=self.s.clip_min_s,
                                             max_s=self.s.clip_max_s, top_n=1)[0]
            length = probe(file).duration
        except Exception as e:
            log.warning("moment %s unreadable: %s", file.name, e)
            file.unlink(missing_ok=True)
            return
        h.score = max(h.score, score)
        if self.pick_first and (h.start < start - 3 or h.end > end + 3):  # something else in the margin was louder
            mid = (start + end) / 2
            h.start, h.end = max(0.0, mid - self.clip_s / 2), min(length, mid + self.clip_s / 2)
        offset = max(0.0, self.at(max(a - extra, self.buf.first_wall)))
        with self.lock:
            said = " ".join(x["text"] for x in self.lines if offset - 2 <= x["at"] < offset + length)
        moment_id = self.store.create(
            "moment", "waiting" if self.pick_first else "made", parent_id=self.id, source_type="live", source=self.job["source"],
            raw_path=str(file), start_s=round(h.start, 1), end_s=round(h.end, 1), score=round(float(h.score), 3),
            title=f"Moment {self.saved_n}", meta={"reason": reason, "at_s": offset, "length_s": round(length, 2), "said": said[:1000]})
        self.event("moment", reason, max(a, self.buf.first_wall))
        if self.pick_first:
            make_room(self.id, self.s.live_max_waiting)
            self.step("clips", detail=f"{waiting(self.id)} moment(s) wait for you · last: {reason}")
        else:
            self.clip_ids += make_clips(self.store.get(moment_id), h)
            self.step("clips", detail=f"{len(self.clip_ids)} clip(s) so far · last: {reason}")
        log.info("live %s moment %s (%s) at %.0f s into the stream", self.id, file.name, reason, offset)

    def save_due(self, everything: bool = False) -> None:
        with self.lock:
            due = [p for p in self.pending if everything or self.buf.latest_end >= p[1] or not self.buf.running]
            self.pending = [p for p in self.pending if p not in due]
        for p in due:
            self.save(*p)

    # ------------------------------------------------ signals
    def heard(self, wall: float, words: list) -> None:
        text = " ".join(w.text for w in words)
        with self.lock:
            self.lines.append({"at": self.at(wall + words[0].start), "text": text[:400]})
        said = f" {' '.join(text.lower().split())} "
        for word in self.opts.get("listen_for") or []:
            if word in said and (hit := next((w for w in words if word.split()[0] in w.text.lower()), None)):
                t = wall + hit.start
                self.add(t - self.clip_s * 0.5, t + self.clip_s * 0.5, f"“{word}” was said", 1.5)

    def chat_usable(self) -> bool:
        if not self.chat or self.chat.error:
            return False
        return bool(self.chat.messages) or time.time() - self.connected < 120  # give it 2 min to show messages

    def chat_talks(self) -> bool:
        return self.chat_usable() and bool(self.chat.messages)

    def measure(self, seg: dict) -> None:
        """Every piece is measured: it is the fallback signal, and it backs up chat spikes."""
        try:
            lv = highlight_ai.segment_levels(seg["file"], self.s.temp_dir)
        except Exception as e:
            log.warning("segment %s unreadable: %s", seg["file"].name, e)
            return
        score = lv["peak"] * (1.0 + lv["reaction"])  # people reacting beats plain game noise
        step = seg["dur"] / max(1, len(lv["per_s"]))
        self.levels.extend((seg["wall_start"] + k * step, v) for k, v in enumerate(lv["per_s"]))
        baseline = statistics.median(self.history) if len(self.history) >= 3 else None
        self.history.append(round(score, 5))
        lift = score / baseline if baseline else 0.0
        self.lifts.append((seg["wall_start"], seg["wall_end"], lift))
        need = self.s.live_audio_with_chat_ratio if self.chat_talks() else self.s.live_highlight_ratio
        if baseline is not None and lift > need:
            mid = (seg["wall_start"] + seg["wall_end"]) / 2
            why = f"audio/action {lift:.1f}x louder" + (" (chat quiet)" if need != self.s.live_highlight_ratio else "")
            self.add(mid - self.clip_s / 2 - 6, mid + self.clip_s / 2 + 6, why, lift)

    def look_at_chat(self) -> None:
        now = time.time()
        if now - self.last_lag > 60:  # measure this stream's chat delay again every minute
            self.last_lag = now
            est = moments.estimate_lag(self.chat.messages, self.levels)
            if est is not None:
                self.lag, self.lag_from = est, "measured"
        sp = self.det.check(self.chat.messages)
        if sp:  # chat reacts `lag` seconds after the moment, so most of the window is before it
            moment = sp.at - self.lag
            a, b = moment - self.clip_s * 0.7 - 4, max(moment + self.clip_s * 0.3 + 4, sp.at + 2)
            louder = max([x for sa, sb, x in self.lifts if sb > moment - 5 and sa < moment + 3] or [0.0])
            reason = sp.reason + (f" + audio {louder:.1f}x" if louder >= 1.3 else "")
            self.add(a, b, reason, sp.score + 0.5 * max(0.0, louder - 1.0))

    def look_at_marks(self, meta: dict) -> None:
        at = float((meta.get("mark") or {}).get("at") or 0)
        if at > self.mark:
            self.mark = at
            if self.add(at - self.clip_s * 0.85, at + self.clip_s * 0.15, "you marked it", 10):
                self.event("mark", "You marked a moment", at)
            else:
                self.event("mark", "This moment is saved already", at)

    # ------------------------------------------------ the connection
    def meta(self) -> dict:
        return (self.store.get(self.id) or {}).get("meta") or {}

    def look_up(self) -> None:
        src = str(self.job["source"])
        if src.startswith("http"):
            try:
                self.info = ingest.probe_url(src)
                self.job["title"] = self.job["title"] or self.info.get("title")
                self.store.update(self.id, title=self.job["title"], meta={"rights": rights.check_url(src)})
            except Exception as e:
                log.info("stream metadata skipped for %s: %s", self.id, e)

    def connect(self) -> None:
        src = str(self.job["source"])
        urls, headers = ingest.resolve_streams(src)
        self.buf = moments.RollingBuffer(urls, headers, self.out, segment_s=min(int(self.s.live_segment_s), 20),  # old .env: 120
                                         keep_s=self.keep_s, max_s=self.s.live_max_hours * 3600 - self.watched,
                                         realtime_input=self.realtime)
        if self.chat:
            self.chat.stop()
            self.chat = None
        if self.s.live_chat and self.opts.get("live_chat", True):
            self.chat = moments.chat_for(src, self.info, self.out / "chat")
            if self.chat:
                self.chat.start()
        self.det = moments.SpikeDetector(ratio=self.s.live_chat_ratio)
        self.connected = self.last_piece = time.time()
        self.step("connect", "done", detail=f"Connected. Keeping only the last {self.kept}"
                                            + (f", watching {self.chat.name}" if self.chat else ", no chat for this site: using audio"))

    def ended(self) -> bool:
        """The recorder has stopped. Is the stream over, or only the connection?"""
        src = str(self.job["source"])
        if self.watched + self.buf.total_s >= self.s.live_max_hours * 3600 - 30:
            self.event("end", f"The longest time to watch a stream is reached ({self.s.live_max_hours:g} hours)")
            return True
        if not src.startswith("http"):
            return True
        if ".m3u8" in src.lower():
            return ingest.playlist_ended(src)
        if ingest.DIRECT_MEDIA.search(src):
            return self.buf.proc.returncode == 0
        try:
            info = ingest.probe_url(src)
        except Exception as e:
            return not ingest.is_network_error(str(e))  # "the channel is not live" is an error at some sites
        return not (info.get("is_live") or info.get("live_status") == "is_live")

    def watch(self) -> None:
        """Until the stream ends or a person stops it. Raises Lost when only the connection ended."""
        first_piece, quiet_s = True, max(60, self.buf.segment_s * 6)
        noted = 0.0
        while True:
            running = self.buf.running  # asked before the last pieces are read
            for seg in self.buf.poll():
                self.last_piece = time.time()
                if first_piece:
                    first_piece = False
                    self.arrived(seg)
                self.measure(seg)
                if self.listener:
                    self.listener.add(seg)
            if self.chat_talks():
                self.look_at_chat()
            meta = self.meta()
            self.look_at_marks(meta)
            self.save_due()
            now = time.time()
            if now - noted > 5:
                noted = now
                self.tell()
                self.write("watching")
            if meta.get("stop_requested"):
                self.buf.stop()
                self.save_due(everything=True)
                self.event("end", "You stopped watching")
                return
            if not running:
                if self.buf.count == 0 and self.began is None:
                    raise RuntimeError("the stream recorder stopped before any video arrived: " + (self.buf.error() or "no details"))
                self.save_due(everything=True)
                if self.ended():
                    self.event("end", "The stream has ended")
                    return
                raise Lost("The connection to the stream was lost")
            if now - self.last_piece > quiet_s:
                self.save_due(everything=True)
                raise Lost(f"No video arrived for {quiet_s} seconds")
            time.sleep(0.5 if self.realtime else 1.0)

    def arrived(self, seg: dict) -> None:
        """The first piece after connecting: note what was missed since the last one."""
        self.lost_at = None
        if self.began is None:
            self.began = seg["wall_start"]
            self.event("start", "Watching began", seg["wall_start"])
            return
        missed = seg["wall_start"] - self.gone_at
        if missed > 1:
            self.gaps.append({"at": self.at(self.gone_at), "s": round(missed, 1)})
        self.event("back", f"Connected again. {missed:.0f} seconds were missed", seg["wall_start"])

    def tell(self) -> None:
        by = (f"{self.chat.name}: {self.det.last_rate * 60:.0f} msgs/min (normal {self.det.baseline * 60:.0f}), "
              f"chat delay {self.lag:.0f} s ({self.lag_from}) + audio" if self.chat_talks()
              else "audio/action levels" + (f" ({self.chat.name} unavailable)" if self.chat else ""))
        self.step("watch", detail=f"{(self.watched + self.buf.total_s) / 60:.0f} min watched · {by} · {len(self.clip_ids)} clip(s) · "
                                  f"only the last {self.kept} on disk")

    def close(self) -> None:
        """The buffer is thrown away; only the saved moments stay."""
        if self.chat:
            self.chat.stop()
        if self.buf:
            self.buf.stop()
            self.watched += self.buf.total_s
            self.gone_at = self.buf.latest_end or self.gone_at
            self.buf.cleanup()
            self.buf = None

    def wait(self, seconds: float) -> bool:
        """False when the person stops it meanwhile."""
        until = time.time() + seconds
        while time.time() < until:
            if self.meta().get("stop_requested"):
                return False
            time.sleep(min(1.0, max(0.01, until - time.time())))
        return True

    def reconnect(self, why: str) -> bool:
        last = why
        if not self.lost_at:
            self.lost_at, self.tries = time.time(), 0
            self.event("lost", why)
        while time.time() - self.lost_at < self.s.live_reconnect_min * 60:
            self.write("reconnecting")
            self.step("watch", detail=f"{why}. Trying again…")
            if not self.wait(WAITS[min(self.tries, len(WAITS) - 1)]):
                self.event("end", "You stopped watching")
                return False
            self.tries += 1
            try:
                self.connect()  # whether it holds shows when the first piece arrives
                return True
            except Exception as e:
                last = str(e)
                log.info("live %s: could not connect again: %s", self.id, e)
                self.close()
        raise RuntimeError(f"the connection to the stream did not come back for {self.s.live_reconnect_min:g} minutes. "
                           f"Moments saved so far are kept; Retry goes on watching. Last answer: {last[:150]}")

    def run(self) -> list[str]:
        self.gone_at = float(self.before.get("gone_at") or self.before.get("seen_at") or time.time())
        progress.start(self.id, STAGES)
        try:
            self.store.update(self.id, status="recording", error=None)
            if self.meta().get("stop_requested"):
                self.store.update(self.id, status="done")
                return []
            self.step("connect", detail="Looking up the stream…")
            self.look_up()
            if self.info.get("live_status") in ENDED and self.began is None:
                self.step("connect", "done", detail="The stream has ended: clipping the recording from its Most replayed parts")
                self.store.update(self.id, source_type="url", status="queued")
                pipeline._dispatch("ingest_source_task", self.id)
                return []
            if self.opts.get("live_transcript"):
                self.listener = Listener(self.heard)
            self.connect()
            self.step("watch", detail="Warming up: learning what normal looks like…")
            while True:
                try:
                    self.watch()
                    break
                except Lost as e:
                    self.close()
                    if not self.reconnect(str(e)):
                        break
            seen = (self.watched + (self.buf.total_s if self.buf else 0)) / 60
            talked = bool(self.chat and self.chat.messages)
            self.step("watch", "done", detail=f"{seen:.0f} min of video seen")
            self.step("clips", "done", detail=f"{waiting(self.id)} moment(s) wait for you" if self.pick_first
                      else f"{len(self.clip_ids)} clip(s) from the spikes")
            self.write("ended")
            self.store.update(self.id, status="done", meta={"clips": len(self.clip_ids), "moment_source": "live chat" if talked else "audio"})
        except Exception as e:
            message = pipeline._fail(self.id, "live recording", e)
            self.event("problem", message)
            self.write("failed")
            pipeline._notify(f"❌ Live job {self.id} stopped: {message}")
        finally:
            if self.listener:
                self.listener.stop()
            self.close()
            tidy()
        return self.clip_ids


def watch(job_id: str, realtime_input: bool = False) -> list[str]:
    return Watch(job_id, realtime_input).run()


# ---------------------------------------------------------------- moments, chosen by a person
class NotPossible(ValueError):
    """Said to the person as it is."""


def waiting(job_id: str) -> int:
    return sum(m["status"] == "waiting" for m in get_store().moments(job_id))


def make_clips(moment: dict, h: highlight_ai.Highlight) -> list[str]:
    store = get_store()
    job = store.get(moment["parent_id"])
    opts = pipeline.job_options(job)
    n = len(store.children(job["id"])) // len(opts["formats"]) + 1
    ids = pipeline._make_clips(job["id"], job, Path(moment["raw_path"]), [h], job["title"], opts,
                               name_prefix=f"{job['title'] or 'Live highlight'} #{n}")
    for cid in ids:
        store.update(cid, meta={"live_reason": moment["meta"]["reason"], "stream_offset_s": moment["meta"]["at_s"], "moment": moment["id"]})
        pipeline._dispatch("render_clip_task", cid)
    return ids


def _moment(moment_id: str) -> dict:
    m = get_store().get(moment_id)
    if not m or m["kind"] != "moment":
        raise LookupError(moment_id)
    return m


def choose(moment_id: str, start: float, end: float) -> list[str]:
    """Make clips of this part of a moment. Another part can be made later."""
    m = _moment(moment_id)
    length = m["meta"]["length_s"]
    start, end = max(0.0, start), min(length, end)
    if not SHORTEST_S <= end - start <= LONGEST_S:
        raise NotPossible(f"A clip has {SHORTEST_S} to {LONGEST_S} seconds, and this moment has {length:.0f}.")
    if not (m["meta"].get("stored") or Path(m["raw_path"]).exists()):
        raise NotPossible("The video of this moment was deleted.")
    if any(c["meta"].get("moment") == m["id"] and abs(c["start_s"] - start) < 0.05 and abs(c["end_s"] - end) < 0.05
           for c in get_store().children(m["parent_id"])):
        raise NotPossible("There is a clip of exactly this part already.")
    if not get_store().transition(m["id"], ("waiting", "made"), "made", start_s=start, end_s=end):
        raise NotPossible("This moment was dropped.")
    return make_clips(m, highlight_ai.Highlight(start, end, m["score"]))


def drop(moment_id: str) -> None:
    m = _moment(moment_id)
    if get_store().transition(m["id"], "waiting", "dropped"):
        Path(m["raw_path"]).unlink(missing_ok=True)
    elif m["status"] != "dropped":
        raise NotPossible("A clip was made of this moment. Reject the clip instead.")


def make_room(job_id: str, most: int) -> None:
    """The weakest moments that nobody chose go first."""
    left = [m for m in get_store().moments(job_id) if m["status"] == "waiting"]
    for m in sorted(left, key=lambda m: m["score"])[:max(0, len(left) - most)]:
        drop(m["id"])


def tidy() -> None:
    """Delete what is no longer needed: moments nobody chose, the video behind finished clips, buffers of stopped jobs."""
    s, store = get_settings(), get_store()
    old = time.time() - s.live_keep_days * 86400
    for m in store.moments():
        file = Path(m["raw_path"])
        if m["updated_at"] > old or not file.exists():
            continue
        if m["status"] == "waiting":
            drop(m["id"])
        elif m["status"] == "made":
            clips = [c for c in store.children(m["parent_id"]) if c["raw_path"] == m["raw_path"]]
            if all(c["status"] in ("published", "rejected") and c["updated_at"] < old for c in clips):
                file.unlink(missing_ok=True)
    for folder in s.live_dir.iterdir() if s.live_dir.is_dir() else ():
        job = store.get(folder.name) if folder.is_dir() else None
        if job and job["status"] != "recording":
            for f in (*folder.glob("buf_*.mp4"), folder / "buffer.csv"):
                f.unlink(missing_ok=True)
            shutil.rmtree(folder / "chat", ignore_errors=True)


def interrupted() -> list[str]:
    """After a restart: the streams that were being watched a moment ago. Ask before JobStore.mark_interrupted()."""
    s = get_settings()
    return [j["id"] for j in get_store().by_status("recording", kind="source")
            if j["source_type"] == "live" and not j["meta"].get("stop_requested")
            and time.time() - ((j["meta"].get("live") or {}).get("seen_at") or 0) < s.live_resume_min * 60]


def go_on(job_ids: list[str]) -> None:
    for job_id in job_ids:
        if get_store().transition(job_id, "failed", "queued", error=None):
            pipeline._dispatch("record_live_task", job_id)
