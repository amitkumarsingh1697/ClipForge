"""Learn from your own published clips.

Every rendered clip remembers the signals that picked it (audio excitement, how much of the audio was people
reacting, the AI's rank and virality guess, which hook style it used). When view counts are refreshed, learn()
compares those signals with the views each clip really got and saves:

  * weights: how much audio vs the AI should count when picking moments (llm_pick),
  * a virality model: a straight-line fit of log(views) on the signals, so "Virality 80/100" means
    "this clip looks like your top 20% of clips so far" instead of a guess,
  * hook styles: average views per hook style (curiosity / question / bold claim), used to pick the next
    clip's hook (mostly the best style, sometimes another one so every style keeps getting tested).

Nothing is trusted until there is enough data: with few clips everything shrinks back to the defaults, and
clips younger than MIN_AGE_H are left out (their view counts are still climbing).
"""
from __future__ import annotations

import json
import logging
import math
import random
import threading
import time
from pathlib import Path

import numpy as np

from app.config import get_settings

log = logging.getLogger(__name__)

FEATURES = ("audio", "reaction", "llm_rank", "llm_virality")
HOOK_STYLES = ("curiosity", "question", "bold_claim")
MIN_CLIPS = 8  # below this nothing is learned
SHRINK = 20  # confidence = n / (n + SHRINK): 8 clips -> 0.29, 20 -> 0.5, 60 -> 0.75
MIN_AGE_H = 48.0
EXPLORE = 0.3  # share of clips that try a hook style other than the best one
DEFAULT_WEIGHTS = {"audio": 0.5, "llm": 0.5}
_lock = threading.Lock()


def _path() -> Path:
    return get_settings().data_dir / "learned.json"


def load() -> dict:
    try:
        return json.loads(_path().read_text())
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(p)


def features_of(meta: dict) -> dict:
    """The signals a clip was picked with, from its meta (missing ones are None)."""
    def num(x):
        try:
            return None if x is None else float(x)
        except (TypeError, ValueError):
            return None
    return {"audio": num(meta.get("audio_score")), "reaction": num(meta.get("reaction_score")),
            "llm_rank": num(meta.get("llm_rank_score")), "llm_virality": num(meta.get("llm_virality"))}


def views_of(meta: dict) -> int:
    return int(meta.get("views_youtube") or 0) + int(meta.get("views_instagram") or 0)


def _rows(clips: list[dict], now: float) -> list[dict]:
    rows = []
    for c in clips:
        m = c.get("meta") or {}
        at = m.get("published_at") or c.get("created_at") or now
        if now - float(at) < MIN_AGE_H * 3600:
            continue
        if m.get("compilation"):
            continue
        rows.append({"id": c["id"], "y": math.log1p(views_of(m)), "views": views_of(m),
                     "f": features_of(m), "hook_style": m.get("hook_style")})
    return rows


def _fit(rows: list[dict]) -> dict | None:
    """Ridge fit of log-views on the standardised features that enough clips have."""
    cols = [k for k in FEATURES if sum(r["f"][k] is not None for r in rows) >= max(MIN_CLIPS, len(rows) // 2)]
    if not cols:
        return None
    X = np.array([[r["f"][k] if r["f"][k] is not None else np.nan for k in cols] for r in rows], float)
    y = np.array([r["y"] for r in rows], float)
    mean = np.nanmean(X, axis=0)
    std = np.nanstd(X, axis=0)
    std[std < 1e-9] = 1.0
    Z = np.nan_to_num((X - mean) / std)  # a missing value counts as average
    yc = y - y.mean()
    lam = 3.0
    coef = np.linalg.solve(Z.T @ Z + lam * np.eye(len(cols)), Z.T @ yc)
    pred = Z @ coef + y.mean()
    ss = float(((y - y.mean()) ** 2).sum()) or 1.0
    r2 = 1.0 - float(((y - pred) ** 2).sum()) / ss
    return {"cols": cols, "mean": mean.tolist(), "std": std.tolist(), "coef": coef.tolist(),
            "intercept": float(y.mean()), "train_pred": sorted(float(p) for p in pred), "r2": round(r2, 3)}


def learn(clips: list[dict], now: float | None = None) -> dict:
    """Refit from published clips (pipeline.refresh_stats calls this). Returns what was learned."""
    now = now or time.time()
    rows = _rows(clips, now)
    n = len(rows)
    out: dict = {"n": n, "updated": now, "weights": dict(DEFAULT_WEIGHTS), "model": None, "hook_styles": {},
                 "confidence": 0.0, "median_views": int(np.median([r["views"] for r in rows])) if rows else 0}
    if n >= MIN_CLIPS:
        conf = n / (n + SHRINK)
        out["confidence"] = round(conf, 3)
        model = _fit(rows)
        if model:
            out["model"] = model
            c = dict(zip(model["cols"], model["coef"]))
            a = max(0.0, c.get("audio", 0.0)) + 0.5 * max(0.0, c.get("reaction", 0.0))
            l = max(0.0, c.get("llm_rank", 0.0)) + 0.5 * max(0.0, c.get("llm_virality", 0.0))
            if a + l > 1e-6:
                w_audio = a / (a + l)
                w_audio = (1 - conf) * 0.5 + conf * w_audio  # shrink toward 50/50
                w_audio = min(0.85, max(0.15, w_audio))
                out["weights"] = {"audio": round(w_audio, 3), "llm": round(1 - w_audio, 3)}
    styles: dict[str, list[float]] = {}
    for r in rows:
        if r["hook_style"] in HOOK_STYLES:
            styles.setdefault(r["hook_style"], []).append(r["y"])
    out["hook_styles"] = {k: {"n": len(v), "mean_log_views": round(float(np.mean(v)), 3),
                              "avg_views": int(round(math.expm1(float(np.mean(v)))))} for k, v in styles.items()}
    with _lock:
        _save(out)
    log.info("learned from %d clips: weights %s", n, out["weights"])
    return out


def weights(data: dict | None = None) -> dict:
    d = data if data is not None else load()
    return d.get("weights") or dict(DEFAULT_WEIGHTS)


def predict_percentile(feats: dict, data: dict | None = None) -> float | None:
    """0-100: where this clip's predicted views land among your own clips (None without a model)."""
    d = data if data is not None else load()
    m = d.get("model")
    if not m:
        return None
    z = []
    for k, mu, sd in zip(m["cols"], m["mean"], m["std"]):
        v = feats.get(k)
        z.append(0.0 if v is None else (float(v) - mu) / sd)
    pred = m["intercept"] + float(np.dot(z, m["coef"]))
    tp = m.get("train_pred") or []
    if not tp:
        return None
    rank = sum(1 for p in tp if p <= pred) / len(tp)
    return round(100 * rank, 1)


def calibrated_virality(heuristic: int, feats: dict, data: dict | None = None) -> int:
    """Blend the built-in score with 'how it compares to your own clips', by how much data there is."""
    d = data if data is not None else load()
    pct = predict_percentile(feats, d)
    if pct is None:
        return int(heuristic)
    conf = float(d.get("confidence") or 0.0)
    return int(round((1 - conf) * heuristic + conf * pct))


def choose_hook_style(available: list[str], data: dict | None = None, rng: random.Random | None = None,
                      used_count: dict[str, int] | None = None, offset: int = 0) -> str | None:
    """Best style by average views (once each has >= 3 clips), with EXPLORE share of tries of the others.
    Before there is data: the least-used style among this video's clips (so styles rotate)."""
    avail = [s for s in HOOK_STYLES if s in available]
    if not avail:
        return None
    rng = rng or random.Random()
    used_count = used_count or {}
    stats = (data if data is not None else load()).get("hook_styles") or {}
    tested = {k: v for k, v in stats.items() if k in avail and v.get("n", 0) >= 3}
    if len(tested) >= 2:
        best = max(tested, key=lambda k: tested[k]["mean_log_views"])
        if rng.random() >= EXPLORE:
            return best
        others = [s for s in avail if s != best]
        return min(others, key=lambda s: (stats.get(s, {}).get("n", 0), used_count.get(s, 0))) if others else best
    # offset = this clip's position among its siblings, so clips rendered at the same time still differ
    return min(avail, key=lambda s: (used_count.get(s, 0), stats.get(s, {}).get("n", 0),
                                     (HOOK_STYLES.index(s) - offset) % len(HOOK_STYLES)))


def summary(data: dict | None = None) -> str:
    d = data if data is not None else load()
    n = d.get("n", 0)
    if n < MIN_CLIPS:
        return (f"Learning from views: {n} of {MIN_CLIPS} clips old enough ({MIN_AGE_H:.0f} h+) so far; "
                "using the default weights until then.")
    w = weights(d)
    hs = d.get("hook_styles") or {}
    best = max(hs, key=lambda k: hs[k]["mean_log_views"]) if hs else None
    return (f"Learned from {n} clips ({d.get('confidence', 0):.0%} confidence): moment picking = "
            f"{w['audio']:.0%} audio, {w['llm']:.0%} AI" + (f"; best hook style so far: {best.replace('_', ' ')} "
                                                               f"(~{hs[best]['avg_views']} views)" if best else ""))
