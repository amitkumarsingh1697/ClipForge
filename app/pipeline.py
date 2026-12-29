"""Job orchestration, independent of Celery so it can run from the CLI and tests.

source job  --ingest-->  N clip jobs  --render-->  awaiting_approval
            --approve-->  publishing  --publish-->  published
"""
from __future__ import annotations

import logging
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from app.config import get_settings
from app.engine.context import carry, current
from app.services import (checks, highlight_ai, ingest, learning, llm, moments, music, reframe, rights, scoring, seo,
                          subtitles, telegram_bot, transcriber, translate, video_editor)
from app.utils import campaigns, progress, runtime_settings
from app.utils.errors import public_error, report
from app.utils.job_store import get_store

log = logging.getLogger(__name__)


_pools: dict[str, ThreadPoolExecutor] = {}


def _fail(job_id: str, doing: str, e: Exception) -> str:
    """Mark a job failed. The person gets a plain message, the log gets the traceback. Returns the message."""
    err = report(e, doing, job_id=job_id)
    progress.fail_active(job_id, err.message)
    get_store().update(job_id, status="failed", error=err.message, meta={"error_code": err.code, "error_ref": err.ref})
    return err.message


def _pool(name: str, workers: int):
    if name not in _pools:
        _pools[name] = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name)
    return _pools[name]


def _dispatch(task_name: str, job_id: str) -> None:
    if ctx := current():
        ctx.dispatch(task_name, job_id)
        return
    mode = get_settings().mode
    if mode == "thread":
        fn = {"ingest_source_task": ingest_source, "render_clip_task": render_clip,
              "publish_clip_task": publish_clip, "record_live_task": record_live}[task_name]
        # one heavy video job at a time; live recorders and light work get their own pools
        pool = _pool("live", 2) if task_name == "record_live_task" else \
            _pool("work", 1) if task_name in ("ingest_source_task", "render_clip_task") else _pool("publish", 1)
        pool.submit(fn, job_id)
        return
    from app import celery_worker

    getattr(celery_worker, task_name).delay(job_id)


def job_options(job: dict) -> dict:
    """Per-job choices (from the UI/API), falling back to settings."""
    s = get_settings()
    o = dict((job.get("meta") or {}).get("options") or {})
    o.setdefault("formats", [f.strip() for f in s.output_formats.split(",") if f.strip()])
    o.setdefault("clips", s.clips_per_source)
    o.setdefault("clip_seconds", s.clip_target_s)
    o.setdefault("captions", s.captions_enabled)
    o.setdefault("caption_style", s.caption_style)
    o.setdefault("hook", s.hook_overlay)
    o.setdefault("progress_bar", s.progress_bar)
    o.setdefault("jump_cuts", s.jump_cuts)
    o.setdefault("zoom", s.zoom_punch)
    o.setdefault("cover_intro", s.cover_intro)
    o.setdefault("tease", s.payoff_tease)
    o.setdefault("replay", s.payoff_replay)
    o.setdefault("beat", s.beat)
    o.setdefault("campaign", None)
    o.setdefault("ranking", scoring.DEFAULT)
    return o


BOOL_OPTS = ("captions", "hook", "progress_bar", "jump_cuts", "zoom", "cover_intro", "tease", "replay", "beat")


def clean_options(formats=None, clips=None, clip_seconds=None, captions=None, caption_style=None,
                  hook=None, progress_bar=None, jump_cuts=None, zoom=None, cover_intro=None,
                  campaign=None, tease=None, replay=None, beat=None, ranking=None, spoken_language=None,
                  captions_language=None) -> dict:
    s = get_settings()
    o: dict = {}
    if formats:
        fs = [f.strip().lower() for f in (formats.split(",") if isinstance(formats, str) else formats) if f.strip()]
        for f in fs:
            video_editor.format_size(f)  # raises on unknown
        o["formats"] = list(dict.fromkeys(fs))
    if clips:
        o["clips"] = max(1, min(10, int(clips)))
    if clip_seconds:
        o["clip_seconds"] = max(s.clip_min_s, min(s.clip_max_s, float(clip_seconds)))
    if captions is not None:
        o["captions"] = bool(captions)
    if caption_style:
        if caption_style not in transcriber.CAPTION_STYLES:
            raise ValueError(f"caption_style must be one of {', '.join(transcriber.CAPTION_STYLES)}")
        o["caption_style"] = caption_style
    if hook is not None:
        o["hook"] = bool(hook)
    if progress_bar is not None:
        o["progress_bar"] = bool(progress_bar)
    for k, v in (("jump_cuts", jump_cuts), ("zoom", zoom), ("cover_intro", cover_intro), ("tease", tease),
                 ("replay", replay), ("beat", beat)):
        if v is not None:
            o[k] = bool(v)
    for k, v in (("spoken_language", spoken_language), ("captions_language", captions_language)):
        if v:
            if v not in subtitles.LANGUAGES and (k, v) != ("captions_language", "spoken"):
                raise ValueError(f"unknown {k.replace('_', ' ')} {v!r}")
            o[k] = v
    if ranking:
        if ranking not in scoring.STRATEGIES:
            raise ValueError(f"ranking must be one of {', '.join(scoring.STRATEGIES)}")
        o["ranking"] = ranking
    if campaign:
        if not campaigns.get(campaign):
            raise ValueError(f"unknown campaign {campaign!r}")
        o["campaign"] = campaign
    return o


def _notify(text: str) -> None:
    s = get_settings()
    if s.telegram_bot_token and s.telegram_owner_chat_id:
        try:
            telegram_bot.send_text(text)
        except Exception as e:  # notification failure must not fail the job
            log.warning("telegram notify failed: %s", e)


# ---------------------------------------------------------------- creation
def submit(source_type: str, source: str, raw_path: Path | None = None, title: str | None = None,
           options: dict | None = None) -> str:
    store = get_store()
    task = "record_live_task" if source_type == "live" else "ingest_source_task"
    job_id = store.create("source", source_type=source_type, source=source,
                          raw_path=str(raw_path) if raw_path else None, title=title,
                          meta={"options": options or {}})
    _dispatch(task, job_id)
    return job_id


def submit_link(url: str, text: str = "") -> str:
    """Used by the Telegram bot: a link that is live goes to the recorder, anything else is downloaded.
    Format words in the message ("landscape", "square", ...) choose the output shapes."""
    words = set(text.lower().replace(",", " ").split())
    fmts = [f for f in video_editor.FORMATS if f in words or (f == "landscape" and "horizontal" in words)]
    opts = clean_options(fmts) if fmts else {}
    job_id = submit("url", url, options=opts)
    shapes = ", ".join(opts.get("formats") or job_options({})["formats"])
    return f"Queued {url} ({shapes}) as job {job_id}. I'll send clips here for approval."


# ---------------------------------------------------------------- ingest
def ingest_source(job_id: str) -> list[str]:
    s, store = get_settings(), get_store()
    job = store.get(job_id)
    P = progress.Stepper(job_id)
    progress.start(job_id, progress.SOURCE_STAGES)
    try:
        raw = Path(job["raw_path"]) if job["raw_path"] else None
        title = job["title"]
        if job["source_type"] == "url":
            store.update(job_id, status="downloading")
            P("download", detail="Connecting to the site…")
            done = _most_replayed(job_id, job, P)
            if done is not None:
                return done
            try:
                raw, meta = ingest.download_url(job["source"], s.raw_dir, on_progress=P)
            except ValueError as e:
                if "live stream" in str(e):  # link turned out to be live: switch to recorder
                    store.update(job_id, source_type="live", status="queued")
                    _dispatch("record_live_task", job_id)
                    return []
                raise
            title = title or meta.get("title")
            risk = rights.assess(meta.pop("rights_info", None), "url")
            store.update(job_id, raw_path=str(raw), title=title, meta={"source": meta, "rights": risk})
            if risk["risk"] == "high":
                _notify(f"{rights.summary_line(risk)} for '{title}'.\n" + "\n".join(f"• {r}" for r in risk["reasons"][:3]))
            P("download", "done", detail=f"{(meta.get('duration') or 0) / 60:.0f} min video downloaded")
        else:
            if job["source_type"] in ("upload", "drive") and not (job.get("meta") or {}).get("rights"):
                store.update(job_id, meta={"rights": rights.assess({"title": title}, "upload")})
            if job["source_type"] == "drive":
                P("download", "done", detail="Copied from Google Drive")
            else:
                P("download", "skipped", detail="Uploaded file, nothing to download")
        if raw is None or not raw.exists():
            raise FileNotFoundError(f"raw file missing for job {job_id}")
        store.update(job_id, status="analyzing")
        opts = job_options(job)
        rs = {**runtime_settings.load(), "spoken_language": opts.get("spoken_language")}
        use_rank = llm.enabled(rs) and rs["llm_rank"]
        if use_rank and scoring.STRATEGIES[opts["ranking"]].reads:
            hls = speech_pick(raw, opts, title, rs, job_id, P)
            if hls:
                return _queue_clips(job_id, job, raw, hls, title, opts, P)
        P("analyze", detail="Scanning loudness, laughter/shouting and on-screen action…")
        hls = highlight_ai.find_highlights(raw, s.temp_dir, target_s=opts["clip_seconds"], min_s=s.clip_min_s,
                                           max_s=s.clip_max_s, top_n=opts["clips"] * (3 if use_rank else 1))
        P("analyze", "done", detail=f"{len(hls)} candidate moments found")
        if use_rank and len(hls) > opts["clips"]:
            P("rank", detail=f"AI is reading what is said in {len(hls)} moments…")
            hls = llm_pick(raw, hls, opts["clips"], title, rs, job_id, opts["ranking"])
            P("rank", "done", detail=f"Picked the best {len(hls)}")
        else:
            hls = hls[:opts["clips"]]
            P("rank", "skipped", detail="AI moment picking is off (AI page)" if not use_rank else "Few candidates")
        if rs.get("keep_words"):  # they are needed again for the captions, so listening now costs nothing extra
            hls = [_whole_sentences(raw, h, rs) for h in hls]
        return _queue_clips(job_id, job, raw, hls, title, opts, P)
    except Exception as e:
        why = _fail(job_id, "ingest", e)
        _notify(f"❌ Job {job_id} failed while ingesting: {why}\nRetry it from the web UI.")
        return []


def _queue_clips(job_id: str, job: dict, raw: Path, hls: list, title: str | None, opts: dict, P) -> list[str]:
    clip_ids = _make_clips(job_id, job, raw, hls, title, opts)
    P("clips", "done", detail=f"{len(clip_ids)} clip(s) queued for rendering")
    get_store().update(job_id, status="done")
    for cid in clip_ids:
        _dispatch("render_clip_task", cid)
    return clip_ids


def _most_replayed(job_id: str, job: dict, P) -> list[str] | None:
    """YouTube's "Most replayed" graph: download only its peaks (not the whole video) and make a clip from
    each. Returns the clip ids, or None when there is no graph (then the whole video is downloaded and
    analysed as before)."""
    s, store = get_settings(), get_store()
    opts = job_options(job)
    if not s.most_replayed or opts.get("most_replayed") is False:
        return None
    try:
        info = ingest.probe_url(job["source"])
    except Exception as e:
        log.info("no metadata for %s: %s", job["source"], e)
        return None
    if info.get("is_live"):
        return None  # download_url switches it to the live recorder
    duration = float(info.get("duration") or 0)
    clip_s = float(opts["clip_seconds"])
    if duration < max(180.0, clip_s * 4):
        return None  # short video: download it all and analyse it
    peaks = moments.heatmap_peaks(info.get("heatmap"), duration, clip_s, int(opts["clips"]))
    if not peaks:
        return None
    pad = 8.0
    ranges = [(max(0.0, a - pad), min(duration, b + pad)) for a, b, _ in peaks]
    got = sum(b - a for a, b in ranges)
    title = job["title"] or info.get("title")
    P("download", detail=f"Most replayed: downloading {len(ranges)} peak moments ({got / 60:.1f} min of "
                         f"{duration / 60:.0f} min)…")
    files = moments.download_sections(job["source"], ranges, s.raw_dir / job_id, on_progress=P)
    meta = {k: info.get(k) for k in ("id", "title", "uploader", "duration", "webpage_url", "extractor")}
    risk = rights.assess({k: info.get(k) for k in rights.RIGHTS_FIELDS}, "url")
    store.update(job_id, raw_path=str(files[0]), title=title,
                 meta={"source": meta, "rights": risk, "moment_source": "most_replayed",
                       "heatmap_peaks": [{"start": a, "end": b, "replayed": v} for a, b, v in peaks]})
    if risk["risk"] == "high":
        _notify(f"{rights.summary_line(risk)} for '{title}'.\n" + "\n".join(f"• {r}" for r in risk["reasons"][:3]))
    P("download", "done", detail=f"Downloaded only the {len(files)} most replayed parts ({got / 60:.1f} min)")
    store.update(job_id, status="analyzing")
    P("analyze", detail="Lining up each clip on its peak…")
    clip_ids: list[str] = []
    for n, (f, (_, _, v)) in enumerate(zip(files, peaks), 1):
        try:
            h = highlight_ai.find_highlights(f, s.temp_dir, target_s=clip_s, min_s=s.clip_min_s,
                                             max_s=s.clip_max_s, top_n=1)[0]
        except Exception as e:
            log.warning("peak %s unreadable: %s", f.name, e)
            continue
        h.score = max(h.score, v * 3)
        h.verdict = {"by": "viewers"}
        clip_ids += _make_clips(job_id, job, f, [h], title, opts,
                                name_prefix=title if len(files) == 1 else f"{title} (part {n})")
    P("analyze", "done", detail=f"{len(clip_ids)} moments from the Most replayed graph")
    P("rank", "skipped", detail="YouTube viewers already picked these (Most replayed)")
    P("clips", "done", detail=f"{len(clip_ids)} clip(s) queued for rendering")
    store.update(job_id, status="done")
    for cid in clip_ids:
        _dispatch("render_clip_task", cid)
    return clip_ids


def _transcript(raw: Path, start: float, end: float, rs: dict) -> list:
    s = get_settings()
    chosen = rs.get("spoken_language")
    return transcriber.transcribe_words(raw, s.temp_dir, start, end - start, model=rs["whisper_model"],
                                        device=s.whisper_device, compute_type=s.whisper_compute_type,
                                        language=chosen or s.whisper_language)


def _heard(raw: Path, start: float, end: float, rs: dict) -> tuple[list, list]:
    """The words as [start, end, text] in the original's seconds, and which of them were hard to hear."""
    found = _transcript(raw, start, end, rs)
    items = [[round(start + w.start, 3), round(start + w.end, 3), w.text] for w in found]
    return items, [[x[0], x[2]] for x, w in zip(items, found, strict=True) if w.unsure]


def _clip_words(job_id: str, meta: dict, raw: Path, start: float, end: float, rs: dict) -> list:
    """What is said in a clip. With `keep_words` the words are kept in the original video's seconds, so that a person can
    correct them: whatever was heard or corrected before is not listened to again, also after the clip was trimmed."""
    if not rs.get("keep_words"):
        return _transcript(raw, start, end, rs)
    kept = meta.get("words") or {"from": start, "to": start, "items": []}
    if not (kept["from"] <= start + 0.01 and end - 0.01 <= kept["to"]):
        heard, unsure = _heard(raw, start, end, rs)
        unsure = (kept.get("unsure") or []) + unsure
        a, b = kept["from"], kept["to"]
        if a < b and a < end and start < b:
            taken = [(x, y) for x, y, _ in kept["items"]] + [(a, b)]
            heard = [w for w in heard if not any(x <= w[0] < y for x, y in taken)]
            kept = {"from": min(a, start), "to": max(b, end), "items": sorted(kept["items"] + heard)}
        else:
            kept = {"from": start, "to": end, "items": heard}
        kept["unsure"] = unsure
        get_store().update(job_id, meta={"words": kept})
    return [transcriber.Word(a - start, min(b, end) - start, t) for a, b, t in kept["items"] if start <= a < end]


def _shown_words(job_id: str, meta: dict, words: list, start: float, end: float, rs: dict, P) -> tuple[list, str | None]:
    """The words for the captions, translated if that was asked for, and what went wrong with it."""
    to = meta.get("captions_language")
    if not to or to in ("spoken", meta.get("spoken_language")) or not words:
        return words, None
    P("transcribe", "active", detail=f"Translating the captions into {subtitles.LANGUAGES[to]}…")
    try:
        spoken = (get_store().get(job_id)["meta"].get("words") or {}).get("items") if rs.get("keep_words") else None
        spoken = spoken or [[round(start + w.start, 3), round(start + w.end, 3), w.text] for w in words]
        found = translate.follow(meta.get("translation"), spoken, to, start, end, rs)
        get_store().update(job_id, meta={"translation": found})
        P("transcribe", "done", detail=f"Captions translated into {subtitles.LANGUAGES[to]}")
        return [transcriber.Word(a - start, min(b, end) - start, t) for a, b, t in found["items"] if start <= a < end], None
    except Exception as e:  # a clip with captions in the spoken language is better than none, if somebody says so
        log.warning("translating the captions failed for %s: %s", job_id, e)
        note = f"The captions are in the language that is spoken, because translating them failed: {public_error(e).message}"
        P("transcribe", "warn", detail=note)
        return words, note


AROUND_S = 6.0  # listened to before and after a moment, to find where its sentences begin and end


def _whole_sentences(raw: Path, h, rs: dict):
    """The same moment without a cut inside a sentence, with what was heard. Unchanged when nothing can be heard."""
    if h.words:
        return h
    s = get_settings()
    try:
        info = video_editor.probe(raw)
        a, b = max(0.0, h.start - AROUND_S), min(info.duration, h.end + AROUND_S)
        words, unsure = _heard(raw, a, b, rs)
    except Exception as e:  # rendering tries again and tells the person
        log.warning("could not listen to %.0f-%.0f s: %s", h.start, h.end, e)
        return h
    start, end = h.start, h.end
    if (start, end) != (0.0, info.duration):
        start, end = scoring.finish_sentences(words, start, end, (a, b), min(s.clip_min_s, h.duration),
                                              max(s.clip_max_s, h.duration))
    return replace(h, start=start, end=end, words={"from": a, "to": b, "items": words, "unsure": unsure})


READ_PIECE_S, READ_AT_MOST_S = 600.0, 45 * 60  # seconds of video in one go; seconds of work before it stops
ENOUGH_WORDS = 40  # a minute, on average. Below that the video is not about what is said


def _read_video(raw: Path, duration: float, rs: dict, P) -> tuple[list, list, float]:
    """Everything that is said, the words that were hard to hear, and up to where. It stops early when listening takes too long."""
    words, unsure, at, began = [], [], 0.0, time.monotonic()
    while at < duration - 0.5 and time.monotonic() - began < READ_AT_MOST_S:
        P("analyze", detail=f"Listening to everything that is said, {at / 60:.0f} of {duration / 60:.0f} min…",
          pct=100 * at / duration)
        piece = min(duration, at + READ_PIECE_S)
        for known, new in zip((words, unsure), _heard(raw, at, piece, rs), strict=True):
            known += new
        at = piece
    return words, unsure, at


def speech_pick(raw: Path, opts: dict, title: str | None, rs: dict, job_id: str, P) -> list | None:
    """Moments chosen from what is said in the whole video. None when that doesn't work here: then the sound decides."""
    s, n = get_settings(), int(opts["clips"])
    strategy = opts["ranking"]
    try:
        duration = video_editor.probe(raw).duration
        if duration <= opts["clip_seconds"] * 1.25:
            return None
        words, unsure, heard = _read_video(raw, duration, rs, P)
        said = scoring.sentences(words)
        if len(words) < ENOUGH_WORDS * heard / 60:
            P("analyze", detail="Little is said in this video, so its sound decides")
            return None
        P("analyze", "done", detail=f"{len(words)} words heard" + (
            f" in the first {heard / 60:.0f} of {duration / 60:.0f} min" if heard < duration - 1 else ""))
        length = (float(opts["clip_seconds"]), float(s.clip_min_s), float(max(s.clip_max_s, opts["clip_seconds"])))
        found = []
        pieces = _pieces(said)
        for i, piece in enumerate(pieces, 1):
            P("rank", detail=f"AI is reading what is said, part {i} of {len(pieces)}…", pct=100 * (i - 1) / len(pieces))
            for a, b, v in llm.propose_moments(piece, title or raw.stem, max(3, n), length, rs, strategy=strategy):
                if span := scoring.fit(piece, a, b, *length[1:]):
                    found.append((*span, v))
        picks: list = []
        for a, b, v in sorted(found, key=lambda x: -x[2]["score"]):
            if len(picks) < n and all(b <= h.start or h.end <= a for h in picks):
                around = {"from": max(0.0, a - 30), "to": min(heard, b + 30)}
                around |= {k: [w for w in found if around["from"] <= w[0] < around["to"]]
                           for k, found in (("items", words), ("unsure", unsure))}
                picks.append(highlight_ai.Highlight(a, b, 0.0, llm_rank=v["score"], verdict={"by": "ai", **v}, words=around))
        if not picks:
            P("rank", detail="The AI found no moment that stands on its own, so the sound decides")
            return None
        P("rank", "done", detail=f"Picked the best {len(picks)} of {len(found)}")
        return sorted(picks, key=lambda h: h.start)
    except Exception as e:
        log.warning("reading the video skipped: %s", e)
        why = public_error(e).message
        get_store().update(job_id, meta={"llm_error": why})
        P("rank", "warn", detail=f"The AI could not read this video ({why}), so its sound decides")
        return None


def _pieces(said: list, seconds: float = 1200.0, letters: int = 24_000) -> list[list]:
    """Parts of a transcript that a model can read in one go. Each begins a minute before the one before it ends."""
    out: list[list] = []
    first = 0
    while first < len(said):
        last, size = first, 0
        while last < len(said) and (last == first or said[last][1] - said[first][0] <= seconds and size <= letters):
            size += len(said[last][2]) + 8
            last += 1
        out.append(said[first:last])
        if last >= len(said):
            break
        again = next((i for i in range(first + 1, last) if said[i][0] >= said[last - 1][1] - 60), last)
        first = again
    return out


def llm_pick(raw: Path, hls: list, n: int, title: str | None, rs: dict, job_id: str,
             strategy: str = scoring.DEFAULT) -> list:
    """Re-rank audio candidates with the LLM using what is said in each; falls back to audio order."""
    import numpy as np

    try:
        hls = [_whole_sentences(raw, h, rs) for h in hls]
        cands = [{"id": i, "start": h.start, "end": h.end, "score": h.score, "transcript": " ".join(
            t for a, _, t in (h.words or {}).get("items", []) if h.start <= a < h.end)} for i, h in enumerate(hls)]
        found = llm.rank_moments(cands, title or raw.stem, rs, strategy=strategy)
        llm_scores = {i: v["score"] for i, v in found.items()}
        audio = np.array([h.score for h in hls], dtype=float)
        a = (audio - audio.mean()) / (audio.std() or 1.0)
        l_raw = np.array([llm_scores.get(i, 5.0) for i in range(len(hls))])
        lz = (l_raw - l_raw.mean()) / (l_raw.std() or 1.0)
        w = learning.weights()  # 50/50 until your own views say otherwise
        order = np.argsort(-(w["audio"] * a + w["llm"] * lz))[:n]
        for i, h in enumerate(hls):
            h.llm_rank = llm_scores.get(i)
            h.verdict = {"by": "ai", **found[i]} if i in found else None
        get_store().update(job_id, meta={"llm_rank": {str(i): llm_scores.get(i) for i in range(len(hls))},
                                         "rank_weights": w})
        return sorted((hls[int(i)] for i in order), key=lambda h: h.start)
    except Exception as e:
        log.warning("LLM ranking skipped: %s", e)
        get_store().update(job_id, meta={"llm_error": public_error(e).message})
        return sorted(sorted(hls, key=lambda h: -h.score)[:n], key=lambda h: h.start)


def _make_clips(parent_id: str, job: dict, raw: Path, hls, title: str | None, opts: dict,
                name_prefix: str | None = None) -> list[str]:
    """One clip job per (highlight, format)."""
    store = get_store()
    base_title = title or Path(job["source"] or raw.name).stem
    ids = []
    for n, h in enumerate(hls, 1):
        by = "live" if job["source_type"] == "live" else "sound" if h.livelier_than is not None else "whole"
        why = {"strategy": opts.get("ranking", scoring.DEFAULT), "livelier_than": h.livelier_than, "by": by,
               **(h.verdict or {})}
        words = {"words": h.words} if h.words and runtime_settings.load().get("keep_words") else {}
        t = name_prefix or (base_title if len(hls) == 1 else f"{base_title} (part {n})")
        for fmt in opts["formats"]:
            ids.append(store.create("clip", parent_id=parent_id, source_type=job["source_type"],
                                    source=job["source"], raw_path=str(raw), start_s=h.start, end_s=h.end,
                                    score=h.score, title=t,
                                    meta={**words, "why": why, "format": fmt, "captions": opts["captions"],
                                          "caption_style": opts.get("caption_style", "pop"),
                                          "hook": opts.get("hook", True),
                                          "progress_bar": opts.get("progress_bar", True),
                                          "jump_cuts": opts.get("jump_cuts", True),
                                          "zoom": opts.get("zoom", True),
                                          "cover_intro": opts.get("cover_intro", True),
                                          "tease": opts.get("tease", True),
                                          "replay": opts.get("replay", True),
                                          "beat": opts.get("beat", True),
                                          "campaign": opts.get("campaign"), "brief": opts.get("brief"),
                                          "spoken_language": opts.get("spoken_language"),
                                          "captions_language": opts.get("captions_language"),
                                          "audio_score": round(float(h.score), 3),
                                          "reaction_score": getattr(h, "reaction", None),
                                          "llm_rank_score": getattr(h, "llm_rank", None)}))
    return ids


# ---------------------------------------------------------------- render
def post_package(title: str, meta: dict | None = None) -> dict:
    """Everything each platform gets: YouTube title/description/tags, Instagram/TikTok/Facebook captions."""
    meta = meta or {}
    md = meta.get("llm") or {}
    src = meta.get("source_info") or {}
    refs = (src.get("video_title") or "", src.get("uploader") or "")
    src_title = seo.fix_spelling(src.get("title") or title or "", *refs)
    title = seo.fix_spelling(title, src_title, *refs)
    md = clean_llm_text(md, src_title, *refs)
    transcript = meta.get("transcript") or ""
    rs = runtime_settings.load()
    cta = rs.get("cta") or ""
    default = rs.get("default_hashtags") or get_settings().default_hashtags
    extra = campaigns.caption_extras(meta.get("campaign"))
    camp_tags = " ".join(t for t in extra.split() if t.startswith("#"))
    mentions = " ".join(t for t in extra.split() if not t.startswith("#"))
    phrases = md.get("search_phrases") or [k.lower() for k in seo.keywords(src_title, transcript, 10)]
    custom = meta.get("caption_custom") or None
    hook = seo.fix_spelling(meta.get("hook_text") or "", src_title, *refs) or None
    keyword = seo.primary_keyword(src_title, src.get("uploader"), phrases)

    def tags(limit: int, platform: str = "youtube") -> list[str]:
        return seo.hashtags(llm_tags=md.get("hashtags"), source_title=src_title, transcript=transcript,
                            default_tags=default, campaign_tags=camp_tags, limit=limit, platform=platform)
    yt_tags = tags(3)  # YouTube shows the first 3 above the title; more than that reads as spam
    caption = md.get("caption")
    short = dict(title=title, hook=hook, caption=caption, search_phrases=phrases, campaign_extra=mentions,
                 custom=custom, summary=md.get("description"), keyword=keyword, reference=src_title, cta=cta)
    return {
        "title": title,
        "keyword": keyword,
        "youtube_category": seo.category_id(src_title, title, md.get("description") or "", " ".join(phrases),
                                            default=get_settings().youtube_category_id),
        "hashtags": yt_tags,
        "youtube_description": seo.youtube_description(
            title=title, hook=hook, caption=caption, summary=md.get("description"), search_phrases=phrases,
            tags=yt_tags, source_title=src_title, uploader=src.get("uploader"), source_url=src.get("url"),
            campaign_extra=mentions, custom=custom, cta=cta),
        "youtube_tags": seo.youtube_tags(title, src_title, phrases, yt_tags, src.get("uploader")),
        "instagram": seo.short_caption(**short, tags=tags(5), max_tags=5),
        "tiktok": seo.short_caption(**short, tags=tags(5, "tiktok"), max_tags=5),
        "facebook": seo.short_caption(**short, tags=tags(3), max_tags=3),
    }


def clean_llm_text(md: dict, source_title: str, *refs: str) -> dict:
    """Spell-check what the AI wrote against the real video title and creator ('Kai Centa' -> 'Kai Cenat',
    'doomday' -> 'doomsday'), and drop repeated search phrases."""
    out = dict(md or {})
    for k in ("title", "hook", "caption", "description", "cover_text"):
        if isinstance(out.get(k), str):
            out[k] = seo.fix_spelling(out[k], source_title, *refs)
    if isinstance(out.get("hooks_by_style"), dict):
        out["hooks_by_style"] = {k: seo.fix_spelling(str(v), source_title, *refs)
                                 for k, v in out["hooks_by_style"].items()}
    for k in ("search_phrases", "hashtags", "keywords"):
        if isinstance(out.get(k), list):
            vals = [seo.fix_spelling(str(v), source_title, *refs) for v in out[k]]
            out[k] = list(dict.fromkeys(vals))
    return out


def _title_key(t: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def unique_title(title: str, job_id: str, parent_id: str | None = None) -> str:
    """No two clips get the same title (YouTube treats copies as duplicates). Checks this video's other clips
    and everything published or scheduled; adds 'Part 2', 'Part 3'... when needed."""
    import re

    title = " ".join((title or "").replace("#Shorts", "").replace("#shorts", "").split())
    if not title:
        return title
    store = get_store()
    others = store.children(parent_id) if parent_id else []
    for st in ("published", "publishing", "scheduled", "awaiting_approval", "approved"):
        others += store.by_status(st)
    used = {_title_key(c["title"]) for c in others if c["id"] != job_id and c.get("title")}
    if _title_key(title) not in used:
        return title
    base = re.sub(r"\s*[|(-]?\s*part \d+\)?$", "", title, flags=re.I).strip()
    for n in range(2, 50):
        cand = f"{base} | Part {n}"[:100] if len(base) <= 88 else f"{base[:88]}… Part {n}"
        if _title_key(cand) not in used:
            return cand
    return title


def caption_text(title: str, meta: dict | None = None) -> str:
    """The full YouTube description (also shown in Telegram for review)."""
    return post_package(title, meta)["youtube_description"]


def virality_score(audio_score: float, llm_score: float | None = None) -> int:
    """0-100. Audio excitement (z-score) through a sigmoid, averaged with the LLM's guess when there is one."""
    import math

    a = 100 / (1 + math.exp(-1.6 * float(audio_score or 0)))
    if llm_score is None:
        return int(round(a))
    return int(round(0.4 * a + 0.6 * max(0.0, min(100.0, float(llm_score)))))


def fallback_hook(title: str | None) -> str | None:
    """Without an LLM: a short version of the source title (first clause, <= 7 words)."""
    if not title:
        return None
    import re

    t = re.split(r"[|\-–—:(\[]", title)[0].strip() or title
    words = t.split()
    return " ".join(words[:7]) + ("…" if len(words) > 7 else "")


def zoom_times(words: list, keywords: set[str], duration: float) -> list[tuple[float, float]]:
    """Punch-ins on keywords (LLM), else on emphasised words, else a gentle rhythm every ~5 s."""
    kws = {k.lower().strip(".,!?") for k in keywords}
    hits = [w for w in words if w.text.lower().strip(".,!?") in kws] or \
           [w for w in words if w.text.endswith("!") or (w.text.isupper() and len(w.text) > 2)]
    spans = [(max(0.0, w.start - 0.05), min(duration, w.end + 0.6)) for w in hits]
    if not spans and duration > 8:
        spans = [(t, min(duration, t + 1.2)) for t in [5.0 * k for k in range(1, int(duration // 5))]]
    merged: list[list[float]] = []
    for a, b in sorted(spans):
        if merged and a - merged[-1][1] < 1.5:
            merged[-1][1] = max(merged[-1][1], b)
        elif not merged or a - merged[-1][1] >= 1.5:
            merged.append([a, b])
    return [(a, b) for a, b in merged][:12]


def make_cover(job_id: str, raw: Path, start: float, end: float, out_w: int, out_h: int,
               crop_path: list | None, text: str | None, payoff: float | None = None,
               highlight: str | None = None) -> tuple[Path, float, dict]:
    """Cover image: the user's own picture, or their chosen moment, or the sharpest frame around the
    payoff (the reaction everyone wants to see: biggest smiling/reacting face, else the sharpest frame), with
    a short line in big outlined capitals and one word in yellow. Returns (image, time, why-this-frame)."""
    s, store = get_settings(), get_store()
    meta = store.get(job_id)["meta"]
    dst = s.processed_dir / f"{job_id}.jpg"
    cover_ass = transcriber.write_ass([], s.temp_dir / f"{job_id}_cover.ass", out_w, out_h,
                                      look=runtime_settings.caption_look(runtime_settings.load()),
                                      style="none", hook=text, hook_seconds=5, animate_hook=False, hook_scale=1.5,
                                      hook_look="thumb", hook_highlight=highlight,
                                      highlight=runtime_settings.brand(runtime_settings.load())["highlight"])
    try:
        custom = meta.get("cover_image")
        if custom and Path(custom).exists():
            return video_editor.cover_from_image(Path(custom), dst, out_w, out_h, cover_ass), start, {}
        crop = None
        crop_x = 0
        if crop_path:
            info = video_editor.probe(raw)
            share = video_editor.crop_width(info, out_w / out_h) / info.width

            def crop(t: float) -> tuple[float, float]:
                left = reframe.place(crop_path, t - start) * (1 - share)
                return left, left + share
        t, why = meta.get("cover_time"), {}
        if t is not None and 0 <= float(t) <= end - start:
            t = start + float(t)
        elif payoff is not None:
            # around the payoff, wide enough to catch the reaction face right after it
            t, why = video_editor.pick_cover_frame(raw, start + max(0.0, payoff - 1.5),
                                                   start + min(end - start, payoff + 1.5), samples=10, crop=crop)
        else:
            t, why = video_editor.pick_cover_frame(raw, start, end, crop=crop)
        if crop_path:
            crop_x = video_editor.even(reframe.place(crop_path, t - start) * (1 - share) * info.width)
        return video_editor.make_cover(raw, dst, t, out_w, out_h, crop_x, cover_ass), t, why
    finally:
        transcriber.forget(cover_ass)


def timed_transcript(words: list, every: float = 4.0) -> str:
    """'[0s] so I jump [4s] and then...' so the LLM can say when the payoff happens."""
    out, mark = [], -every
    for w in words:
        if w.start - mark >= every:
            mark = w.start
            out.append(f"[{w.start:.0f}s]")
        out.append(w.text)
    return " ".join(out)


def remap_words_spans(words: list, spans: list) -> list:
    """Words for the final video: every span is played in order, a word inside a span shows there
    (so a line in the payoff is captioned in the tease, the body and the replay)."""
    out, acc = [], 0.0
    for sp in spans:
        a, b = sp[0], sp[1]
        speed = sp[2] if len(sp) > 2 and sp[2] else 1.0
        for w in words:
            if a <= w.start < b:
                out.append(transcriber.Word(acc + (w.start - a) / speed, acc + (min(w.end, b) - a) / speed, w.text))
        acc += (b - a) / speed
    return sorted(out, key=lambda w: w.start)


def plan_edit(words: list, duration: float, keep, payoff: float | None, tease: bool, replay: bool,
              max_total: float = 180.0) -> tuple[list, dict]:
    """Final span list: [payoff tease] + body (jump cuts) + [slow-mo replay]. Returns (spans, info)."""
    body = [(a, b, 1.0) for a, b in keep] if keep else [(0.0, duration, 1.0)]
    info = {"tease": None, "replay": None}
    body_len = video_editor.spans_duration(body)
    spans = list(body)
    if payoff is not None and replay and body_len + 4.5 <= max_total and duration >= 8:
        a, b = max(0.0, payoff - 2.0), min(duration, payoff + 1.0)
        if b - a >= 1.5:
            spans.append((a, b, 0.7))
            info["replay"] = (a, b)
    if payoff is not None and tease and payoff >= 4.0 and video_editor.spans_duration(spans) + 2.2 <= max_total:
        a, b = max(0.0, payoff - 1.2), min(duration, payoff + 0.8)
        if b - a >= 1.0:
            spans.insert(0, (a, b, 1.0))
            info["tease"] = (a, b)
    return spans, info


def _crop_path(job_id: str, meta: dict, raw: Path, start: float, duration: float, info, aspect: float,
               words: list) -> list:
    """Where the picture is cut, moment by moment: as a person chose it, else on whoever speaks (see reframe)."""
    moves = meta.get("crop_moves") or []
    people = 0
    if meta.get("crop") is not None:  # one place for the whole clip
        path = [[0.0, max(0.0, min(1.0, float(meta["crop"])))]]
    else:
        wide = video_editor.crop_width(info, aspect)
        x = video_editor.find_crop_x(raw, start, duration, info, target_aspect=aspect)
        still = min(1.0, x / max(1, info.width - wide))
        try:
            path, people = reframe.find(raw, start, duration, info, wide / info.width, words, still)
        except Exception as e:  # a still picture is better than no clip
            log.warning("following faces failed for %s: %s", job_id, e)
            path = [[0.0, round(still, 4)]]
    if moves:
        path = reframe.corrected(path, moves, start, duration)
    get_store().update(job_id, meta={"crop_at": round(path[0][1], 3), "crop_path": path, "crop_people": people})
    return path


def render_clip(job_id: str) -> Path | None:
    s, store = get_settings(), get_store()
    if not store.transition(job_id, ("queued", "failed"), "rendering"):
        return None
    job = store.get(job_id)
    P = progress.Stepper(job_id)
    progress.start(job_id, progress.CLIP_STAGES)
    try:
        raw = Path(job["raw_path"])
        start, end = float(job["start_s"]), float(job["end_s"])
        store.update(job_id, meta={"caption_error": None, "llm_error": None})  # clear notes from earlier renders
        meta = store.get(job_id)["meta"]
        fmt = meta.get("format", "vertical")
        out_w, out_h = video_editor.format_size(fmt)
        style = meta.get("caption_style", s.caption_style) if meta.get("captions", s.captions_enabled) else "none"
        if style != "none" and not video_editor.can_burn_captions():
            style = "none"
            store.update(job_id, meta={"caption_error": "ffmpeg was built without libass; install ffmpeg-full "
                                                        "(brew install ffmpeg-full) to get captions"})
        rs = {**runtime_settings.load(), "spoken_language": meta.get("spoken_language")}
        if meta.get("brief"):
            rs["brand_notes"] = f"{rs.get('brand_notes') or ''}\nWhat these clips are for: {meta['brief']}".strip()
        brand = runtime_settings.brand(rs)
        use_llm_meta = llm.enabled(rs) and rs["llm_titles"]
        want_cuts = meta.get("jump_cuts", s.jump_cuts)
        words: list = []
        duration = end - start
        P("transcribe", detail=f"Listening to {duration:.0f} s of audio ({rs['whisper_model']} model)…")
        try:
            words = _clip_words(job_id, meta, raw, start, end, rs)
            P("transcribe", "done", detail=f"{len(words)} words heard" if words else "No clear speech (action-only clip)")
        except Exception as e:  # captions are optional; never lose the clip over them
            log.warning("transcription failed for %s: %s", job_id, e)
            store.update(job_id, meta={"caption_error": f"transcription failed: {public_error(e).message}"})
            P("transcribe", "warn", detail=f"Failed, continuing without captions: {public_error(e).message}")
        shown, note = _shown_words(job_id, meta, words, start, end, rs, P) if style != "none" else (words, None)
        parent = store.get(job["parent_id"]) if job.get("parent_id") else None
        pmeta = (parent or {}).get("meta") or {}
        source_title = (parent or {}).get("title") or job["title"] or ""
        src = pmeta.get("source") or {}
        refs = (src.get("title") or "", src.get("uploader") or "", src.get("channel") or "")
        source_title = seo.fix_spelling(source_title, *refs)
        store.update(job_id, meta={"transcript": " ".join(w.text for w in words)[:3000],
                                   "source_info": {"title": source_title, "uploader": src.get("uploader"),
                                                   "video_title": src.get("title"),
                                                   "url": src.get("webpage_url") or (job["source"] if str(job.get("source") or "").startswith("http") else None)}})
        md: dict = dict(meta.get("llm") or {})
        if use_llm_meta and (not md or meta.get("llm_refresh")):
            P("ai", detail=f"{rs['llm_model']} is writing the hook, title, description and hashtags…")
            try:
                used = [x for c in (store.children(job["parent_id"]) if job.get("parent_id") else [])
                        if c["id"] != job_id for x in (c["meta"].get("hook_text"), c["title"])]
                md = clean_llm_text(llm.clip_metadata(timed_transcript(words), source_title, fmt, rs,
                                                      avoid=used[:12]), source_title, *refs)
                store.update(job_id, meta={"llm": md, "llm_refresh": False})
                P("ai", "done", detail=f"Title: {md.get('title') or '?'} · {len(md.get('hashtags') or [])} hashtags")
            except Exception as e:
                log.warning("LLM metadata skipped for %s: %s", job_id, e)
                store.update(job_id, meta={"llm_error": public_error(e).message})
                P("ai", "warn", detail=f"AI failed ({public_error(e).message}); using automatic SEO from the source title")
        elif md:
            P("ai", "done", detail="Kept the AI text from before")
        else:
            P("ai", "done", detail="AI is off: automatic SEO from the source title and transcript")
        if not meta.get("title_locked"):
            new_title = unique_title(md.get("title") or job["title"] or "", job_id, job.get("parent_id"))
            if new_title and new_title != job["title"]:
                store.update(job_id, title=new_title)
                job["title"] = new_title
        hook, hook_style = None, None
        if meta.get("hook", s.hook_overlay):
            by_style = md.get("hooks_by_style") or {}
            if not meta.get("hook_custom") and by_style:
                hook_style = meta.get("hook_style") if meta.get("hook_style") in by_style else None
                if hook_style is None:  # A/B test: rotate styles, then favour the one your views prefer
                    sibs = store.children(job["parent_id"]) if job.get("parent_id") else []
                    used: dict[str, int] = {}
                    for c in sibs:
                        st = (c.get("meta") or {}).get("hook_style")
                        if c["id"] != job_id and st:
                            used[st] = used.get(st, 0) + 1
                    import random
                    order = sorted(c["id"] for c in sibs) or [job_id]
                    hook_style = learning.choose_hook_style(list(by_style), rng=random.Random(job_id), used_count=used,
                                                            offset=order.index(job_id) if job_id in order else 0)
            hook = meta.get("hook_custom") or (by_style.get(hook_style) if hook_style else None) or md.get("hook") \
                or fallback_hook(source_title)
            if hook and not meta.get("hook_custom"):
                hook = seo.fix_spelling(hook, source_title, *refs)

        P("plan", detail="Finding the payoff moment and dead air…")
        keep = None
        if want_cuts and len(words) >= 6:
            keep = video_editor.jump_cut_spans(words, duration,
                                               gap_is_dead=video_editor.dead_gap_checker(raw, start, duration))
        want_tease, want_replay = meta.get("tease", s.payoff_tease), meta.get("replay", s.payoff_replay)
        payoff, payoff_src = None, None
        llm_p = md.get("payoff_second")  # also used for the cover frame and a punch-in, so always found
        if llm_p is not None and 2.5 <= float(llm_p) <= duration - 0.5:
            payoff, payoff_src = float(llm_p), "AI"
        else:
            try:
                payoff, _strength = video_editor.payoff_time(raw, start, duration)
                payoff_src = "audio/motion peak"
            except Exception as e:
                log.warning("payoff detection failed for %s: %s", job_id, e)
        if keep and payoff is not None and video_editor.remap_time(payoff, keep) is None:
            keep = [(a, b) for a, b in keep] + [(max(0.0, payoff - 1.0), min(duration, payoff + 1.0))]
            keep = _merge_spans(keep)
        spans, info = plan_edit(words, duration, keep, payoff, want_tease, want_replay)
        out_words = remap_words_spans(words, spans)
        shown_words = out_words if shown is words else remap_words_spans(shown, spans)
        out_dur = video_editor.spans_duration(spans)
        tease_len = (info["tease"][1] - info["tease"][0]) if info["tease"] else 0.0
        labels, zooms, r_start = [], None, out_dur
        if info["replay"]:
            ra, rb = info["replay"]
            r_start = out_dur - (rb - ra) / 0.7
            labels.append((r_start, out_dur, "INSTANT REPLAY"))
        if meta.get("zoom", s.zoom_punch):
            body_words = [w for w in out_words if tease_len <= w.start < (r_start if info["replay"] else out_dur)]
            zooms = [z for z in zoom_times(body_words, set(md.get("keywords") or []), out_dur)
                     if z[0] >= tease_len and (not info["replay"] or z[1] <= r_start)]
            if info["tease"]:
                zooms.insert(0, (0.0, tease_len, 0.18))
            if info["replay"]:
                zooms.append((r_start + 0.3, out_dur, 0.3))
            # punch in on the payoff inside the body too
            if payoff is not None:
                for t in video_editor.remap_all(payoff, spans):
                    if tease_len + 0.2 < t < (r_start if info["replay"] else out_dur) - 0.2:
                        zooms.append((max(tease_len, t - 0.3), t + 1.0, 0.2))
            zooms.sort()
        try:
            store.update(job_id, meta={"sound": checks.sound(raw, start, duration)})
        except Exception as e:  # only for a warning
            log.warning("the sound of %s was not measured: %s", job_id, e)
        ass = transcriber.write_ass(shown_words, s.temp_dir / f"{job_id}.ass", out_w, out_h,
                                    runtime_settings.caption_look(rs), style=style, hook=hook, hook_seconds=s.hook_seconds,
                                    keywords=set(md.get("keywords") or []),
                                    watermark=(rs.get("watermark") or "").strip() or None, labels=labels,
                                    highlight=brand["highlight"], keyword_color=brand["keyword"],
                                    hook_colors=(brand["hook_text"], brand["hook_background"]),
                                    logo=bool(brand["logo"]))
        plan_bits = []
        if payoff is not None:
            plan_bits.append(f"payoff at {payoff:.1f} s ({payoff_src})")
        if keep:
            plan_bits.append(f"{len(keep) - 1} jump cuts")
        if info["tease"]:
            plan_bits.append("2 s payoff tease at the start")
        if info["replay"]:
            plan_bits.append("slow-mo replay at the end (loops)")
        if zooms:
            plan_bits.append(f"{len(zooms)} zooms")
        P("plan", "done", detail=", ".join(plan_bits) or "Plain cut")

        out = s.processed_dir / f"{job_id}.mp4"
        info_src = video_editor.probe(raw)
        crop_path = None
        if info_src.aspect > (out_w / out_h) * 1.01:
            crop_path = _crop_path(job_id, meta, raw, start, duration, info_src, out_w / out_h, words)
        # Cover first: it is also the clip's opening frames, so every platform shows it as the thumbnail.
        P("cover", detail="Picking the most expressive frame and adding bold text…")
        cover, cover_t = None, start
        try:
            cover_text = meta.get("cover_text") or md.get("cover_text") or hook
            cover_word = None if meta.get("cover_text") else md.get("cover_word")
            cover, cover_t, why = make_cover(job_id, raw, start, end, out_w, out_h, crop_path, cover_text,
                                             payoff=payoff, highlight=cover_word)
            bits = [f"Frame at {cover_t - start:.1f} s"]
            if why.get("face"):
                bits.append("biggest face" + (" (smiling)" if why.get("smile") else ""))
            if cover_text:
                bits.append(f"text '{cover_text}'")
            P("cover", "done", detail=", ".join(bits))
        except Exception as e:
            log.warning("cover failed for %s: %s", job_id, e)
            P("cover", "warn", detail=f"No cover: {public_error(e).message}")
        intro = cover if (cover and meta.get("cover_intro", s.cover_intro)) else None
        track = None
        if meta.get("beat", s.beat):
            try:
                track = music.pick_track(s.data_dir, job_id)
            except Exception as e:
                log.warning("no background track: %s", e)
        P("render", detail=f"Encoding {out_dur:.0f} s at {out_w}x{out_h}" + (f" with beat '{track.stem}'" if track else ""), pct=0)
        video_editor.render_clip(raw, out, start, end, ass_file=ass, out_w=out_w, out_h=out_h, crop_path=crop_path,
                                 progress_bar=meta.get("progress_bar", s.progress_bar), keep=spans,
                                 zoom_times=zooms, intro_image=intro, music=track,
                                 bar_color=brand["highlight"].lstrip("#"), logo=brand["logo"],
                                 music_volume=runtime_settings.beat_volume(rs),
                                 on_progress=lambda pct: P("render", pct=pct))
        P("render", "done", detail=f"{out.stat().st_size / 1e6:.1f} MB")
        transcriber.forget(ass)
        if cover:
            store.update(job_id, meta={"cover_path": str(cover),
                                       "cover_offset_ms": 0 if intro else int((cover_t - start) * 1000)})
        score = virality_score(meta.get("audio_score", job.get("score") or 0), md.get("virality"))
        feats = learning.features_of({**meta, "llm_virality": md.get("virality")})
        score = learning.calibrated_virality(score, feats)
        store.update(job_id, output_path=str(out), score=score,
                     meta={"caption_words": len(shown) if style != "none" else 0, "caption_note": note,
                           # As a file too, in the times of the finished clip. The cover is shown first
                           "cues": subtitles.cues(shown_words, 0.25 if intro else 0.0) if style != "none" else [], "hook_text": hook,
                           "hook_style": hook_style if hook and not meta.get("hook_custom") else None,
                           "llm_virality": md.get("virality"),
                           "virality": score, "duration": round(out_dur, 1),
                           "cuts": (len(keep) - 1 + (keep[0][0] > 0) + (keep[-1][1] < duration - 0.01)) if keep else 0,
                           "seconds_removed": round(duration - sum(b - a for a, b in keep), 1) if keep else 0,
                           "zooms": len(zooms or []), "payoff_s": round(payoff, 1) if payoff is not None else None,
                           "tease": bool(info["tease"]), "replay": bool(info["replay"]),
                           "beat_track": track.name if track else None})
        if not rs.get("keep_words"):  # the hosted edition looks when somebody asks: the brand can change until then
            heard = {"items": [[w.start, w.end, w.text] for w in words], "unsure": [[w.start, w.text] for w in words if w.unsure]}
            now = store.get(job_id)
            store.update(job_id, meta={"checks": checks.find(now["meta"] | {"words": heard}, start=0.0, end=duration,
                                                             title=now["title"] or "")})
        P("finish", detail="Sending to Telegram for review…" if s.telegram_bot_token else "Saving…")
        store.transition(job_id, "rendering", "awaiting_approval")
        _send_for_review(job_id)
        P("finish", "done", detail="Ready for review")
        return out
    except Exception as e:
        _notify(f"❌ Clip {job_id} failed to render: {_fail(job_id, 'render', e)}")
        return None


PREVIEW_WORDS = "This is how your captions look".split()


def brand_preview(dst: Path, fmt: str = "vertical", style: str | None = None) -> Path:
    """A picture of the brand's look, taken out of a real 3-second render, so it can't differ from the clips."""
    import cv2
    import numpy as np

    s, rs = get_settings(), runtime_settings.load()
    brand = runtime_settings.brand(rs)
    out_w, out_h = video_editor.format_size(fmt)
    style = style or s.caption_style
    if not video_editor.can_burn_captions():
        raise RuntimeError("ffmpeg was built without libass")
    # A quiet studio background: any other picture would compete with the brand's colours
    y, x = np.mgrid[0:out_h, 0:out_w]
    light = np.exp(-(((x / out_w - 0.5) / 0.55) ** 2 + ((y / out_h - 0.38) / 0.42) ** 2))
    still, base = s.temp_dir / f"{dst.stem}_bg.png", s.temp_dir / f"{dst.stem}_bg.mp4"
    cv2.imwrite(str(still), (np.array([62, 52, 48]) + light[..., None] * np.array([92, 80, 76])).astype("uint8"))
    video_editor.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", still, "-t", "3", "-r", "30", "-c:v", "libx264",
                      "-preset", "ultrafast", "-pix_fmt", "yuv420p", base])
    words = [transcriber.Word(0.45 * i, 0.45 * i + 0.42, w) for i, w in enumerate(PREVIEW_WORDS)]
    ass = transcriber.write_ass(words, s.temp_dir / f"{dst.stem}.ass", out_w, out_h,
                                runtime_settings.caption_look(rs), style=style, hook="Your hook goes here", hook_seconds=3,
                                keywords={"captions"}, watermark=(rs.get("watermark") or "").strip() or None,
                                highlight=brand["highlight"], keyword_color=brand["keyword"],
                                hook_colors=(brand["hook_text"], brand["hook_background"]),
                                logo=bool(brand["logo"]))
    clip = video_editor.render_clip(base, s.temp_dir / f"{dst.stem}.mp4", 0, 3, ass_file=ass, out_w=out_w, out_h=out_h,
                                    crop_x=0, progress_bar=s.progress_bar, bar_color=brand["highlight"].lstrip("#"),
                                    logo=brand["logo"])
    # In the second group of words, while a word in the highlight colour is next to the green keyword
    video_editor.run(["ffmpeg", "-y", "-v", "error", "-ss", "1.55", "-i", clip, "-frames:v", "1", "-q:v", "3", dst])
    transcriber.forget(ass)
    return dst


def _merge_spans(spans: list) -> list:
    out: list[list[float]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _send_for_review(job_id: str) -> None:
    s, store = get_settings(), get_store()
    if not (s.telegram_bot_token and s.telegram_owner_chat_id):
        return
    job = store.get(job_id)
    meta = job["meta"]
    out = Path(job["output_path"])
    send = out
    if out.stat().st_size > s.max_output_mb * 1024 * 1024:
        send = video_editor.make_preview(out, s.temp_dir / f"{job_id}_preview.mp4", s.max_output_mb - 3)
    parent = store.get(job["parent_id"]) if job.get("parent_id") else None
    risk = rights.summary_line((parent or {}).get("meta", {}).get("rights"))
    camp = campaigns.get(meta.get("campaign"))
    extras = []
    if meta.get("cuts"):
        extras.append(f"✂️ {meta['cuts']} jump cuts, {meta.get('seconds_removed', 0):.0f}s of dead air removed")
    if camp:
        extras.append(f"💰 Campaign: {camp['name']}")
    if risk:
        extras.append(risk)
    try:
        mid = telegram_bot.send_for_approval(
            job_id, send, f"🔥 Virality {meta.get('virality', '?')}/100\n"
                          f"🪝 {meta.get('hook_text') or '(no hook)'}\n\n{caption_text(job['title'] or '', meta)}\n\n"
                          f"{meta.get('duration', 0):.0f}s {meta.get('format', '')} clip"
                          + ("\n" + "\n".join(extras) if extras else "")
                          + ("\n(preview: full quality is kept for publishing)" if send != out else ""),
            cover=Path(meta["cover_path"]) if meta.get("cover_path") else None)
        store.update(job_id, meta={"telegram_message_id": mid})
    except Exception as e:
        log.warning("telegram review send failed: %s", e)
    finally:
        if send != out:
            send.unlink(missing_ok=True)


# ---------------------------------------------------------------- editing
EDITABLE_AFTER = ("awaiting_approval", "approved", "failed", "scheduled")


def edit_clip(job_id: str, title: str | None = None, hook: str | None = None, caption: str | None = None,
              cover_text: str | None = None, cover_time: float | None = None,
              cover_image: bytes | None = None, cover_reset: bool = False) -> str:
    """Change a clip's title/caption (instant) or its hook/cover (re-renders the clip, ~1 min)."""
    s, store = get_settings(), get_store()
    job = store.get(job_id)
    if not job or job["kind"] != "clip":
        raise ValueError("unknown clip")
    if job["status"] not in EDITABLE_AFTER:
        raise ValueError(f"clip is {job['status']}; wait until it's ready")
    changed, rerender = [], False
    if title is not None and title.strip():
        store.update(job_id, title=title.strip()[:100], meta={"title_locked": True})
        changed.append("title")
    if caption is not None:
        store.update(job_id, meta={"caption_custom": caption.strip()[:2000]})
        changed.append("caption")
    if hook is not None:
        store.update(job_id, meta={"hook_custom": " ".join(hook.split())[:80] or None, "hook": bool(hook.strip())})
        changed.append("hook")
        rerender = True
    if cover_text is not None:
        store.update(job_id, meta={"cover_text": cover_text.strip()[:80] or None})
        changed.append("cover text")
        rerender = True
    if cover_time is not None:
        store.update(job_id, meta={"cover_time": max(0.0, float(cover_time)), "cover_image": None})
        changed.append("cover frame")
        rerender = True
    if cover_image:
        p = s.processed_dir / f"{job_id}_custom_cover.jpg"
        p.write_bytes(cover_image)
        store.update(job_id, meta={"cover_image": str(p)})
        changed.append("cover image")
        rerender = True
    if cover_reset:
        store.update(job_id, meta={"cover_image": None, "cover_time": None, "cover_text": None})
        changed.append("cover")
        rerender = True
    if not changed:
        return "Nothing to change"
    if rerender:
        store.update(job_id, status="queued", error=None)
        _dispatch("render_clip_task", job_id)
        return f"Updated {', '.join(changed)}. Re-making the clip; the new version will appear in about a minute."
    return f"Updated {', '.join(changed)}."


# ---------------------------------------------------------------- approval
def chosen_platforms(meta: dict, configured: dict[str, bool] | None = None) -> list[str]:
    """Where this clip will be posted: the platforms picked for it, else every connected one."""
    from app.services import social_publisher as sp

    configured = configured if configured is not None else sp.publishers_configured()
    picked = meta.get("platforms")
    keys = [k for k in sp.PLATFORM_KEYS if configured.get(k)]
    return [k for k in keys if k in picked] if picked else keys


def set_platforms(job_id: str, platforms: list[str] | None) -> list[str]:
    """platforms=None (or empty) resets to 'all connected platforms'."""
    from app.services import social_publisher as sp

    store = get_store()
    if not store.get(job_id):
        raise ValueError("unknown clip")
    bad = [p for p in platforms or [] if p not in sp.PLATFORM_KEYS]
    if bad:
        raise ValueError(f"unknown platform {', '.join(bad)}")
    store.update(job_id, meta={"platforms": list(dict.fromkeys(platforms)) if platforms else None})
    return chosen_platforms(store.get(job_id)["meta"])


def toggle_platform(job_id: str, platform: str) -> list[str]:
    """Telegram toggle: flip one platform on or off for this clip, keeping at least one."""
    store = get_store()
    job = store.get(job_id)
    if not job:
        raise ValueError("unknown clip")
    current = chosen_platforms(job["meta"])
    if platform in current:
        if len(current) == 1:
            raise ValueError("keep at least one platform")
        current.remove(platform)
    else:
        current.append(platform)
    return set_platforms(job_id, current)


def similar_recent(job_id: str, spacing_min: float | None = None) -> dict | None:
    """Another clip from the same video that went out (or is scheduled) less than spacing_min minutes ago or
    later. Returns {"id", "title", "at" (epoch s), "next_slot" (epoch s)} or None."""
    import time as _t
    from datetime import datetime

    spacing = float(get_settings().publish_spacing_min if spacing_min is None else spacing_min) * 60
    store = get_store()
    job = store.get(job_id)
    if not job or spacing <= 0:
        return None
    sibs = store.children(job["parent_id"]) if job.get("parent_id") else []
    key = _title_key(job.get("title") or "")
    sibs += [c for st in ("published", "publishing", "scheduled") for c in store.by_status(st)
             if key and _title_key(c.get("title") or "") == key]
    latest = None
    for c in sibs:
        if c["id"] == job_id or c["status"] not in ("published", "publishing", "scheduled"):
            continue
        m = c["meta"]
        at = m.get("posted_at")
        if c["status"] == "scheduled" and m.get("publish_at"):
            try:
                at = datetime.fromisoformat(m["publish_at"]).timestamp()
            except ValueError:
                at = None
        at = float(at or c.get("updated_at") or 0)
        if latest is None or at > latest[0]:
            latest = (at, c)
    if not latest or _t.time() - latest[0] >= spacing:
        return None
    at, c = latest
    return {"id": c["id"], "title": c["title"], "at": at, "next_slot": max(_t.time(), at + spacing)}


def approve(job_id: str, publish_at: str | None = None, platforms: list[str] | None = None,
            force: bool = False) -> str:
    """publish_at: optional ISO time (UTC or with offset). Until then the clip waits as 'scheduled'.
    platforms: optional subset of connected platforms; default is all of them.
    Without force, a clip whose sibling from the same video went out minutes ago is scheduled for the next
    free slot instead (PUBLISH_SPACING_MIN), so the channel doesn't post near-duplicates back to back."""
    from datetime import datetime, timezone

    from app.services import social_publisher as sp

    store = get_store()
    job = store.get(job_id)
    if not job:
        return "Unknown job"
    configured = sp.publishers_configured()
    if platforms is not None and any(configured.values()):
        if not [p for p in platforms if configured.get(p)]:
            raise ValueError("none of the chosen platforms is connected")
        set_platforms(job_id, platforms)
    if not any(configured.values()):
        if store.transition(job_id, "awaiting_approval", "approved"):
            return ("Approved and saved. Connect YouTube, Instagram or TikTok in the web UI (Publishing) "
                    "to post automatically; until then download it from the UI.")
        return f"Already {job['status']}"
    if not publish_at and not force and job["status"] in ("awaiting_approval", "approved"):
        near = similar_recent(job_id)
        if near:
            when = datetime.fromtimestamp(near["next_slot"], timezone.utc)
            if store.transition(job_id, ("awaiting_approval", "approved"), "scheduled"):
                store.update(job_id, meta={"publish_at": when.isoformat(), "spaced_after": near["id"]})
                mins = max(1, round((near["next_slot"] - datetime.now(timezone.utc).timestamp()) / 60))
                return (f"Scheduled in {mins} min ({when.isoformat(timespec='minutes')}): a similar clip from "
                        f"the same video (\"{near['title']}\") went out just before. Posting near-duplicates "
                        f"minutes apart looks like spam. Publish now anyway, or merge them into a compilation.")
            return f"Already {job['status']}"
    if publish_at:
        when = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when > datetime.now(timezone.utc):
            if store.transition(job_id, ("awaiting_approval", "approved", "scheduled"), "scheduled"):
                store.update(job_id, meta={"publish_at": when.astimezone(timezone.utc).isoformat()})
                return f"Scheduled for {when.isoformat(timespec='minutes')}"
            return f"Already {job['status']}"
    if store.transition(job_id, ("awaiting_approval", "approved", "scheduled"), "publishing"):
        import time as _t

        store.update(job_id, meta={"posted_at": _t.time()})
        _dispatch("publish_clip_task", job_id)
        return "Approved, publishing now"
    job = store.get(job_id)
    return f"Already {job['status']}"


def make_compilation(clip_ids: list[str], title: str | None = None, background: bool = False) -> str:
    """Merge finished clips (best from one video) into one longer video, as a new clip waiting for approval.
    Better than posting near-identical Shorts minutes apart. The originals are left as they are."""
    store = get_store()
    clips = [store.get(i) for i in dict.fromkeys(clip_ids)]
    clips = [c for c in clips if c and c["kind"] == "clip" and c.get("output_path") and Path(c["output_path"]).exists()]
    if len(clips) < 2:
        raise ValueError("pick at least 2 finished clips")
    clips.sort(key=lambda c: (c.get("parent_id") or "", float(c.get("start_s") or 0)))
    first = clips[0]
    fm = first["meta"]
    fmt = fm.get("format", "vertical")
    out_w, out_h = video_editor.format_size(fmt)
    src = fm.get("source_info") or {}
    base = seo.fix_spelling(src.get("title") or first["title"] or "Clips", src.get("video_title") or "",
                            src.get("uploader") or "")
    name = title or f"{fallback_hook(base) or base} | Best Moments"
    job_id = store.create("clip", status="rendering", parent_id=first.get("parent_id"),
                          source_type=first.get("source_type"), source=first.get("source"),
                          raw_path=first.get("raw_path"), start_s=first.get("start_s"),
                          end_s=clips[-1].get("end_s"), score=max(float(c.get("score") or 0) for c in clips),
                          title=name[:100],
                          meta={"format": fmt, "compilation_of": [c["id"] for c in clips], "title_locked": bool(title),
                                "source_info": src, "llm": {k: v for k, v in (fm.get("llm") or {}).items()
                                                           if k in ("search_phrases", "hashtags", "keywords")},
                                "hook_text": None, "cover_path": fm.get("cover_path"), "campaign": fm.get("campaign")})
    if not title:
        store.update(job_id, title=unique_title(name, job_id, first.get("parent_id")))
    progress.start(job_id, [("render", "Join the clips into one video"), ("finish", "Send for review")])
    if background:
        import threading

        threading.Thread(target=carry(_render_compilation), args=(job_id, clips, out_w, out_h), daemon=True).start()
    else:
        _render_compilation(job_id, clips, out_w, out_h)
    return job_id


def _render_compilation(job_id: str, clips: list[dict], out_w: int, out_h: int) -> None:
    from app.services.video_editor import concat_clips

    store = get_store()
    P = progress.Stepper(job_id)
    try:
        out = get_settings().processed_dir / f"{job_id}.mp4"
        P("render", detail=f"Joining {len(clips)} clips…", pct=0)
        concat_clips([Path(c["output_path"]) for c in clips], out, out_w, out_h, on_progress=lambda p: P("render", pct=p))
        P("render", "done", detail=f"{out.stat().st_size / 1e6:.1f} MB")
        dur = video_editor.probe(out).duration
        store.update(job_id, output_path=str(out), meta={"duration": round(dur, 1)})
        for c in clips:
            store.update(c["id"], meta={"merged_into": job_id})
        store.transition(job_id, "rendering", "awaiting_approval")
        P("finish", "done", detail=f"{dur:.0f} s compilation ready for review")
    except Exception as e:
        _fail(job_id, "compilation", e)


def run_due_schedules() -> int:
    """Publish scheduled clips whose time has come. Called every 30 s by the serve/poll loop."""
    from datetime import datetime, timezone

    store, n = get_store(), 0
    now = datetime.now(timezone.utc)
    for job in store.by_status("scheduled"):
        at = job["meta"].get("publish_at")
        try:
            due = not at or datetime.fromisoformat(at) <= now
        except ValueError:
            due = True
        if due and store.transition(job["id"], "scheduled", "publishing"):
            store.update(job["id"], meta={"posted_at": now.timestamp()})
            _dispatch("publish_clip_task", job["id"])
            n += 1
    return n


def reject(job_id: str) -> str:
    store = get_store()
    job = store.get(job_id)
    if job and store.transition(job_id, "awaiting_approval", "rejected"):
        if job.get("output_path"):
            Path(job["output_path"]).unlink(missing_ok=True)
        return "Rejected and deleted"
    return f"Already {job['status']}" if job else "Unknown job"


# ---------------------------------------------------------------- publish
def publish_clip(job_id: str) -> dict:
    from app.services import social_publisher as sp

    store = get_store()
    job = store.get(job_id)
    if not job or job["status"] != "publishing":
        return {}
    meta = job["meta"]
    video = Path(job["output_path"])
    pkg = post_package(job["title"] or "", meta)
    configured = sp.publishers_configured()
    targets = chosen_platforms(meta, configured)
    todo = [t for t in targets if not meta.get(f"{t}_id")]  # idempotent: a retry skips what already succeeded
    F = "publish_progress"
    progress.start(job_id, progress.publish_stages(todo), field=F)
    store.update(job_id, meta={"post": pkg})
    results, errors, skipped, warnings = {}, [], [], []
    if not targets:
        errors.append("no publisher configured (connect YouTube, Instagram, Facebook or TikTok in Publishing)")
    cover = Path(meta["cover_path"]) if meta.get("cover_path") else None

    def stepper(platform: str):
        return progress.Stepper(job_id, field=F, prefix=f"{platform}.")

    def save_id(platform: str):
        """Called as soon as a platform has the post, so a crash or a retry after that can't post it twice."""
        def save(post_id: str | None) -> None:
            store.update(job_id, meta={f"{platform}_id": post_id})
        return save

    def failed(platform: str, e: Exception) -> None:
        why = report(e, f"{platform} publishing", job_id=job_id).message
        errors.append(f"{progress.PLATFORM_LABEL[platform]}: {why}")
        progress.fail_active(job_id, why, field=F)
        progress.skip_pending(job_id, field=F, reason="Stopped after the error above", prefix=f"{platform}.")

    if "youtube" in todo:
        P = stepper("youtube")
        try:
            is_short = meta.get("format", "vertical") != "landscape" and float(meta.get("duration") or 0) <= 180
            vid = sp.upload_youtube(video, pkg.get("title") or job["title"] or "Clip", pkg["youtube_description"],
                                    tags=pkg["youtube_tags"], shorts=is_short, thumbnail=cover, on_step=P,
                                    category_id=pkg.get("youtube_category"), on_id=save_id("youtube"))
            results["youtube_id"], results["youtube_short"] = vid, is_short
            store.update(job_id, meta={"youtube_id": vid, "youtube_short": is_short})
            P("visibility", detail="Asking YouTube who can see it…")
            want = get_settings().youtube_privacy
            try:
                st = sp.youtube_status([vid]).get(vid, {})
                results["youtube_privacy"] = st.get("privacy")
                if st.get("privacy") == want:
                    P("visibility", "done", detail=f"{st.get('privacy', '?').title()}: anyone can find and watch it"
                      if want == "public" else f"{st.get('privacy')} (as set in YOUTUBE_PRIVACY)")
                else:
                    msg = f"YouTube shows it as {st.get('privacy') or 'unknown'}, not {want}."
                    if want == "public" and st.get("privacy") == "private":
                        msg += " " + sp.LOCKED_HELP
                    P("visibility", "warn", detail=msg)
                    warnings.append(f"YouTube: {msg}")
            except Exception as e:
                P("visibility", "warn", detail=f"Couldn't read it back ({public_error(e).message}); check YouTube Studio")
            url = f"https://youtube.com/shorts/{vid}" if is_short else f"https://youtu.be/{vid}"
            P("link", "done", detail=url)
        except Exception as e:
            failed("youtube", e)
    if "instagram" in todo:
        P = stepper("instagram")
        try:
            results["instagram_id"] = sp.upload_instagram(video, pkg["instagram"],
                                                          thumb_offset_ms=meta.get("cover_offset_ms"), on_step=P,
                                                          on_id=save_id("instagram"))
            results["instagram_permalink"] = sp.instagram_permalink(results["instagram_id"])
            P("link", "done", detail=results["instagram_permalink"] or "Posted (link not available yet)")
        except Exception as e:
            failed("instagram", e)
    if "facebook" in todo:
        P = stepper("facebook")
        if float(meta.get("duration") or 0) > sp.FB_REEL_MAX_S:
            skipped.append(f"Facebook (Reels must be {sp.FB_REEL_MAX_S} s or shorter)")
            progress.skip_pending(job_id, field=F, reason=f"Reels must be {sp.FB_REEL_MAX_S} s or shorter",
                                  prefix="facebook.")
        else:
            try:
                results["facebook_id"] = sp.upload_facebook(video, pkg["facebook"], on_step=P,
                                                            on_id=save_id("facebook"))
            except Exception as e:
                failed("facebook", e)
    if "tiktok" in todo:
        P = stepper("tiktok")
        try:
            results["tiktok_id"] = sp.upload_tiktok(video, pkg["tiktok"], cover_ms=meta.get("cover_offset_ms") or 0,
                                                    on_step=P, on_id=save_id("tiktok"))
        except Exception as e:
            failed("tiktok", e)
    store.update(job_id, meta={**results, "publish_warnings": warnings})
    if not errors and skipped and not any(meta.get(f"{t}_id") or results.get(f"{t}_id") for t in targets):
        errors.extend(skipped)  # nothing was posted anywhere
    if errors:
        store.update(job_id, status="failed", error="; ".join(errors))
        _notify(f"⚠️ Clip {job_id} publish problems: {'; '.join(errors)}")
    else:
        store.update(job_id, status="published", meta={"published_at": meta.get("published_at") or time.time()})
        links = campaigns.post_links({**meta, **results})
        camp = campaigns.get(meta.get("campaign"))
        msg = "✅ Published:\n" + "\n".join(f"{l['platform']}: {l['url']}" for l in links)
        if skipped:
            msg += "\n\nSkipped: " + "; ".join(skipped)
        if warnings:
            msg += "\n\n⚠️ " + "\n⚠️ ".join(warnings)
        if camp:
            msg += f"\n\n💰 Submit these links to {camp['name']}" + (f": {camp['url']}" if camp.get("url") else "")
        _notify(msg)
    return results


def make_youtube_public(job_ids: list[str] | None = None) -> list[dict]:
    """Switch published clips that are private/unlisted on YouTube to public (and report locked ones)."""
    from app.services import social_publisher as sp

    store = get_store()
    clips = [c for c in store.by_status("published") if c["meta"].get("youtube_id")
             and (job_ids is None or c["id"] in job_ids)]
    out = []
    for c in clips:
        vid = c["meta"]["youtube_id"]
        try:
            before = sp.youtube_status([vid]).get(vid, {})
            if before.get("privacy") == "public":
                st = before
            else:
                st = sp.set_youtube_privacy(vid, "public")
            ok = st.get("privacy") == "public"
            note = "public" if ok else f"still {st.get('privacy')}: " + sp.LOCKED_HELP
        except Exception as e:
            st, ok, note = {}, False, public_error(e).message
        store.update(c["id"], meta={"youtube_privacy": st.get("privacy"), "youtube_public_note": None if ok else note})
        out.append({"id": c["id"], "youtube_id": vid, "title": c["title"], "privacy": st.get("privacy"),
                    "ok": ok, "note": note})
    return out


def refresh_stats() -> dict:
    """Read view counts of published clips and estimate campaign earnings."""
    from app.services import social_publisher as sp

    store = get_store()
    clips = store.by_status("published")
    yt_ids = [c["meta"]["youtube_id"] for c in clips if c["meta"].get("youtube_id")]
    errors = []
    yt, yt_status = {}, {}
    try:
        yt_status = sp.youtube_status(yt_ids)
        yt = {k: v["views"] for k, v in yt_status.items()}
    except Exception:
        try:
            yt = sp.youtube_views(yt_ids)
        except Exception as e:
            errors.append(f"YouTube views: {public_error(e).message} (reconnect YouTube to allow reading views)")
    for c in clips:
        st = yt_status.get(c["meta"].get("youtube_id"))
        if st:
            store.update(c["id"], meta={"youtube_privacy": st["privacy"]})
    total_views, total_est = 0, 0.0
    for c in clips:
        m = c["meta"]
        views = yt.get(m.get("youtube_id"), m.get("views_youtube") or 0)
        ig = m.get("views_instagram") or 0
        if m.get("instagram_id"):
            try:
                ig = sp.instagram_views(m["instagram_id"]) or ig
            except Exception as e:
                errors.append(f"Instagram views: {public_error(e).message}")
        camp = campaigns.get(m.get("campaign"))
        est = campaigns.estimate(views + ig, camp["cpm"]) if camp else 0.0
        store.update(c["id"], meta={"views_youtube": views, "views_instagram": ig, "earnings_est": est})
        total_views += views + ig
        total_est += est
    learned_txt = None
    try:  # compare what picked each clip with the views it really got
        learned_txt = learning.summary(learning.learn(store.by_status("published")))
    except Exception as e:
        log.warning("learning from views failed: %s", e)
    return {"clips": len(clips), "views": total_views, "earnings_est": round(total_est, 2),
            "not_public": sum(1 for v in yt_status.values() if v.get("privacy") != "public"),
            "learning": learned_txt, "errors": list(dict.fromkeys(errors))}


def start_scheduler(interval_s: float = 30.0) -> None:
    """Background loop that publishes scheduled clips on time (serve / poll processes)."""
    import threading
    import time

    if _pools.get("_scheduler"):
        return

    def loop():
        while True:
            try:
                run_due_schedules()
            except Exception:
                log.exception("scheduler tick failed")
            time.sleep(interval_s)

    _pools["_scheduler"] = threading.Thread(target=loop, daemon=True, name="scheduler")
    _pools["_scheduler"].start()


def check_text(url: str) -> str:
    """Copyright check as a chat message (Telegram /check)."""
    try:
        r = rights.check_url(url)
    except Exception as e:
        return f"Couldn't check that link: {public_error(e).message}"
    lines = [rights.summary_line(r), f"{r.get('title') or url}" + (f" — {r['uploader']}" if r.get("uploader") else ""),
             ""] + [f"• {x}" for x in r["reasons"]] + ["", "What to do:"] + [f"• {x}" for x in r["advice"]]
    lines.append("\n(An estimate from public info, not legal advice.)")
    return "\n".join(lines)


# ---------------------------------------------------------------- live
LIVE_STAGES = [
    ("connect", "Connect to the stream"),
    ("watch", "Watch chat & audio for spikes (only the last few minutes are kept)"),
    ("clips", "Save the moments as clips"),
]


def record_live(job_id: str, realtime_input: bool = False) -> list[str]:
    """Watch a live stream without recording all of it.

    A rolling buffer keeps only the last LIVE_BUFFER_S seconds. Live chat (YouTube/Twitch) is watched for
    spikes (sudden speed-ups, floods of "LMAO"/"💀"/"clip it"); the buffer window around each spike becomes a
    clip and the rest is overwritten. Without readable chat, a segment much louder/busier than the recent
    baseline is the spike. A stream that has already ended goes to the normal link path (Most replayed)."""
    s, store = get_settings(), get_store()
    job = store.get(job_id)
    out_dir = s.live_dir / job_id
    opts = job_options(job)
    clip_ids: list[str] = []
    clip_s = float(opts["clip_seconds"])
    P = progress.Stepper(job_id)
    progress.start(job_id, LIVE_STAGES)
    buf = chat = None
    try:
        store.update(job_id, status="recording")
        P("connect", detail="Looking up the stream…")
        info: dict = {}
        src = job["source"]
        if str(src).startswith("http"):
            try:
                info = ingest.probe_url(src)
                store.update(job_id, title=job["title"] or info.get("title"),
                             meta={"rights": rights.check_url(src)})
                job["title"] = job["title"] or info.get("title")
            except Exception as e:
                log.info("stream metadata skipped for %s: %s", job_id, e)
            if info.get("live_status") in ("was_live", "not_live", "post_live"):
                P("connect", "done", detail="The stream has ended: clipping the recording from its Most replayed parts")
                store.update(job_id, source_type="url", status="queued")
                _dispatch("ingest_source_task", job_id)
                return []
        urls, headers = ingest.resolve_streams(src)
        # A moment is saved a little after it happened, so the buffer must hold at least one clip plus that delay.
        keep_s = max(s.live_buffer_s, int(clip_s) + 60)
        kept = f"{keep_s // 60} min" if keep_s >= 120 else f"{keep_s} s"
        buf = moments.RollingBuffer(urls, headers, out_dir, segment_s=min(int(s.live_segment_s), 20),  # old .env: 120
                                    keep_s=keep_s,
                                    max_s=s.live_max_hours * 3600, realtime_input=realtime_input)
        if s.live_chat and opts.get("live_chat", True):
            chat = moments.chat_for(str(src), info, out_dir / "chat")
            if chat:
                chat.start()
        P("connect", "done", detail=f"Connected. Keeping only the last {kept}"
                                    + (f", watching {chat.name}" if chat else ", no chat for this site: using audio"))
        det = moments.SpikeDetector(ratio=s.live_chat_ratio)
        pending: list[tuple[float, float, str, float]] = []  # (from, to, reason, score) waiting for the post-roll
        history: list[float] = []
        t_start, last_note, n_spikes = time.time(), 0.0, 0

        def stop_requested() -> bool:
            return bool((store.get(job_id) or {}).get("meta", {}).get("stop_requested"))

        def chat_usable() -> bool:
            if not chat or chat.error:
                return False
            return bool(chat.messages) or time.time() - t_start < 120  # give it 2 min to show messages

        saved: list[tuple[float, float]] = []

        def overlap(a: float, b: float, c: float, d: float) -> float:
            return max(0.0, min(b, d) - max(a, c)) / max(1e-6, min(b - a, d - c))

        def add_pending(a: float, b: float, reason: str, score: float) -> None:
            """Queue a window; one moment seen by both audio and chat becomes one clip, not two."""
            if any(overlap(a, b, c, d) > 0.5 for c, d in saved):
                return
            for i, (c, d, r, sc) in enumerate(pending):
                if overlap(a, b, c, d) > 0.5:
                    why = r if reason in r else f"{r} + {reason}"
                    pending[i] = (min(a, c), max(b, d), why, max(sc, score) + 0.25)
                    return
            pending.append((a, b, reason, score))

        def save(a: float, b: float, reason: str, score: float) -> None:
            nonlocal n_spikes
            saved.append((a, b))
            n_spikes += 1
            got = buf.save_window(a, b, out_dir / f"moment_{n_spikes:03d}.mp4")
            if not got:
                return
            f, ws, we = got
            try:
                h = highlight_ai.find_highlights(f, s.temp_dir, target_s=clip_s, min_s=s.clip_min_s,
                                                 max_s=s.clip_max_s, top_n=1)[0]
            except Exception as e:
                log.warning("moment %s unreadable: %s", f.name, e)
                return
            h.score = max(h.score, score)
            new = _make_clips(job_id, job, f, [h], job["title"], opts,
                              name_prefix=f"{job['title'] or 'Live highlight'} #{len(clip_ids) // len(opts['formats']) + 1}")
            t0 = buf.first_wall
            for cid in new:
                store.update(cid, meta={"live_reason": reason, "stream_offset_s": round(max(0.0, a - t0), 1)})
            clip_ids.extend(new)
            for cid in new:
                _dispatch("render_clip_task", cid)
            P("clips", detail=f"{len(clip_ids)} clip(s) so far · last: {reason}")
            log.info("live %s moment %s (%s) at %.0f s into the stream", job_id, f.name, reason, a - t0)

        P("watch", detail="Warming up: learning what normal chat speed looks like…")
        levels: list[tuple[float, float]] = []  # (wall second, loudness) to line chat up with the stream
        seg_lifts: list[tuple[float, float, float]] = []  # (wall start, wall end, loudness vs recent)
        lag, lag_src, last_lag = float(s.live_chat_lag_s), "default", 0.0

        def audio_lift_near(a: float, b: float) -> float:
            return max([x for sa, sb, x in seg_lifts if sb > a and sa < b] or [0.0])

        while True:
            for seg in buf.poll():
                try:  # every piece is measured: it is the fallback signal and it backs up chat spikes
                    lv = highlight_ai.segment_levels(seg["file"], s.temp_dir)
                except Exception as e:
                    log.warning("segment %s unreadable: %s", seg["file"].name, e)
                    continue
                score = lv["peak"] * (1.0 + lv["reaction"])  # people reacting beats plain game noise
                step = seg["dur"] / max(1, len(lv["per_s"]))
                levels += [(seg["wall_start"] + k * step, v) for k, v in enumerate(lv["per_s"])]
                del levels[:-600]
                baseline = statistics.median(history[-10:]) if len(history) >= 3 else None
                history.append(score)
                lift = score / baseline if baseline else 0.0
                seg_lifts.append((seg["wall_start"], seg["wall_end"], lift))
                del seg_lifts[:-60]
                need = s.live_audio_with_chat_ratio if chat_usable() and chat.messages else s.live_highlight_ratio
                if baseline is not None and lift > need:
                    mid = (seg["wall_start"] + seg["wall_end"]) / 2
                    why = f"audio/action {lift:.1f}x louder" + (" (chat quiet)" if need != s.live_highlight_ratio else "")
                    add_pending(mid - clip_s / 2 - 6, mid + clip_s / 2 + 6, why, lift)
            if chat_usable() and chat.messages:
                now = time.time()
                if now - last_lag > 60:  # re-measure this stream's chat delay every minute
                    last_lag = now
                    est = moments.estimate_lag(chat.messages, levels)
                    if est is not None:
                        lag, lag_src = est, "measured"
                sp = det.check(chat.messages)
                if sp:  # chat reacts `lag` seconds after the moment, so most of the window is before it
                    moment = sp.at - lag
                    a, b = moment - clip_s * 0.7 - 4, max(moment + clip_s * 0.3 + 4, sp.at + 2)
                    al = audio_lift_near(moment - 5, moment + 3)
                    reason = sp.reason + (f" + audio {al:.1f}x" if al >= 1.3 else "")
                    add_pending(a, b, reason, sp.score + 0.5 * max(0.0, al - 1.0))
            ready = [p for p in pending if buf.latest_end >= p[1] or not buf.running]
            for p in ready:
                pending.remove(p)
                save(*p)
            now = time.time()
            if now - last_note > 5:
                last_note = now
                sig = (f"{chat.name}: {det.last_rate * 60:.0f} msgs/min (normal {det.baseline * 60:.0f}), "
                       f"chat delay {lag:.0f} s ({lag_src}) + audio"
                       if chat_usable() and chat.messages else
                       ("audio/action levels" + (f" ({chat.name} unavailable)" if chat else "")))
                P("watch", detail=f"{(now - t_start) / 60:.0f} min watched · {sig} · {len(clip_ids)} clip(s) · "
                                  f"only the last {kept} on disk")
            if not buf.running:
                if buf.count == 0:
                    raise RuntimeError("the stream recorder stopped before any video arrived: "
                                       + (buf.error() or "no details"))
                break
            if stop_requested():
                buf.stop()
                for p in pending:
                    save(*p)
                break
            time.sleep(1.0 if not realtime_input else 0.5)
        P("watch", "done", detail=f"Watched {(time.time() - t_start) / 60:.0f} min, {buf.total_s / 60:.0f} min of video seen")
        P("clips", "done", detail=f"{len(clip_ids)} clip(s) from the spikes")
        store.update(job_id, status="done", meta={"segments": buf.count, "clips": len(clip_ids),
                                                  "moment_source": "live chat" if chat and chat.messages else "audio"})
    except Exception as e:
        _notify(f"❌ Live job {job_id} stopped: {_fail(job_id, 'live recording', e)}")
    finally:
        if chat:
            chat.stop()
        if buf:
            buf.stop()
            buf.cleanup()  # the buffer is thrown away; only the saved moments stay
    return clip_ids
