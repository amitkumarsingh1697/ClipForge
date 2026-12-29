"""Audio/visual peak detection for cuts.

FIX: the spec said "isolate the best 15-60 second chunk" from volume spikes but
never defined the window, what happens with clips shorter than 15 s, or how a
long VOD / stream yields more than one clip. This module:
  * scores every 0.5 s hop by loudness (RMS dB), onset strength (gunshots,
    impacts) and optionally visual motion,
  * slides a window of the target length and takes the top-N non-overlapping
    windows,
  * snaps window edges to nearby quiet moments so a cut doesn't land mid-word,
  * returns the whole clip when it is already short enough.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from app.utils.media import extract_audio, probe

log = logging.getLogger(__name__)
HOP_S = 0.5


@dataclass
class Highlight:
    start: float
    end: float
    score: float
    reaction: float | None = None  # how much of the window is people laughing/shouting (vs game noise)
    llm_rank: float | None = None  # the AI's 0-10 score, when AI ranking ran
    livelier_than: float | None = None  # the share of all possible windows of this video that are quieter
    verdict: dict | None = None  # the AI's judgement: see scoring.verdict
    words: dict | None = None  # {"from", "to", "items"}: what was heard around it, in the video's seconds

    @property
    def duration(self) -> float:
        return self.end - self.start


def _z(x: np.ndarray) -> np.ndarray:
    sd = float(x.std())
    return (x - float(x.mean())) / sd if sd > 1e-9 else np.zeros_like(x)


def reaction_curve(y: np.ndarray, sr: int, n_hops: int) -> np.ndarray:
    """Per HOP_S: how much the sound is people reacting (laughing, shouting, screaming) rather than game noise.

    No model download needed; three cheap audio features do most of the work:
      * voice band share: energy between 250 Hz and 4 kHz (voices) vs everything else (bass hits, hiss),
      * tonality (1 - spectral flatness): voices and screams have pitch, explosions/gunfire/static are noise,
      * laughter rhythm: "ha-ha-ha" pulses the loudness 3-7 times a second.
    Loud x voice-like x tonal, plus a bonus for the laughter rhythm. Returns raw (not z-scored) values >= 0."""
    n_fft, hop = 1024, 512
    fps = sr / hop
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    voice = (freqs >= 250) & (freqs <= 4000)
    band = (freqs >= 100) & (freqs <= 4000)
    win = np.hanning(n_fft).astype(np.float32)
    env, vshare, tonal = [], [], []
    block = int(sr * 60)
    for b0 in range(0, len(y), block):  # 1-minute blocks keep memory flat on 3-hour videos
        seg = y[b0:b0 + block + n_fft]
        if len(seg) < n_fft:
            break
        nfr = 1 + (len(seg) - n_fft) // hop
        nfr = min(nfr, int(np.ceil(min(block, len(y) - b0) / hop)))
        idx = np.arange(n_fft)[None, :] + hop * np.arange(nfr)[:, None]
        P = np.abs(np.fft.rfft(seg[idx] * win, axis=1)) ** 2 + 1e-12
        tot = P.sum(axis=1)
        env.append(np.sqrt(tot / n_fft))
        vshare.append(P[:, voice].sum(axis=1) / tot)
        pb = P[:, band]
        flat = np.exp(np.log(pb).mean(axis=1)) / pb.mean(axis=1)
        tonal.append(1.0 - np.clip(flat, 0.0, 1.0))
    if not env:
        return np.zeros(n_hops)
    env, vshare, tonal = np.concatenate(env), np.concatenate(vshare), np.concatenate(tonal)
    per = int(round(HOP_S * fps))
    lw = int(round(1.5 * fps))
    mf = np.fft.rfftfreq(lw, 1 / fps)
    lmask, amask = (mf >= 3) & (mf <= 7), (mf >= 1) & (mf <= 15)
    hann = np.hanning(lw)
    out = np.zeros(n_hops)
    db = 20 * np.log10(env + 1e-6)
    ref = float(np.percentile(db, 95)) if db.size else 0.0
    for i in range(n_hops):
        a, b = i * per, (i + 1) * per
        if a >= len(env):
            break
        w = env[a:b]
        vt = float(np.average(vshare[a:b] * tonal[a:b], weights=w + 1e-9))
        loud = float(np.clip((db[a:b].mean() - ref + 40) / 40, 0.0, 1.0))  # 0 = 40 dB below the loud parts
        c = (a + b) // 2
        seg = env[max(0, c - lw // 2): max(0, c - lw // 2) + lw]
        laugh = 0.0
        if len(seg) == lw and seg.mean() > 0:
            spec = np.abs(np.fft.rfft((seg - seg.mean()) * hann)) ** 2
            laugh = float(spec[lmask].sum() / (spec[amask].sum() + 1e-12))
        out[i] = loud * vt * (1.0 + 2.0 * laugh)
    return out


def audio_curves(wav: Path, sr: int = 22050) -> tuple[np.ndarray, np.ndarray]:
    """(excitement, reaction) per HOP_S. Excitement is z-scored and smoothed; it mixes loudness, sudden
    sounds and the reaction curve, so people laughing/shouting beats a loud game with nobody reacting."""
    import librosa

    y, sr = librosa.load(str(wav), sr=sr, mono=True)
    if y.size == 0:
        return np.zeros(1), np.zeros(1)
    hop = int(sr * HOP_S)
    rms = librosa.feature.rms(y=y, frame_length=hop * 2, hop_length=hop)[0]
    rms_db = librosa.amplitude_to_db(rms + 1e-10, ref=np.max)
    onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    n = min(len(rms_db), len(onset))
    react = reaction_curve(y, sr, n)
    score = 0.4 * _z(rms_db[:n]) + 0.2 * _z(onset[:n]) + 0.4 * _z(react)
    k = 3  # 1.5 s smoothing
    sm = np.ones(k) / k
    return np.convolve(score, sm, mode="same"), np.convolve(react, sm, mode="same")


def audio_curve(wav: Path, sr: int = 22050) -> np.ndarray:
    """Excitement score per HOP_S of audio (z-scored, smoothed)."""
    return audio_curves(wav, sr)[0]


def motion_curve(video: Path, n_hops: int) -> np.ndarray:
    """Mean frame-difference per hop (cheap proxy for on-screen action)."""
    import cv2

    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, int(round(fps * HOP_S)))
    vals, prev, i = [], None, 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if i % step == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            g = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY).astype(np.float32)
            vals.append(0.0 if prev is None else float(np.abs(g - prev).mean()))
            prev = g
        i += 1
    cap.release()
    arr = np.array(vals or [0.0])
    out = np.zeros(n_hops)
    m = min(n_hops, len(arr))
    out[:m] = arr[:m]
    return _z(out)


def select_windows(curve: np.ndarray, duration: float, target_s: float, min_s: float,
                   max_s: float, top_n: int, reaction: np.ndarray | None = None) -> list[Highlight]:
    picks = _select_windows(curve, duration, target_s, min_s, max_s, top_n)
    if reaction is not None and reaction.size:
        for h in picks:
            a, b = int(h.start / HOP_S), max(int(h.start / HOP_S) + 1, int(h.end / HOP_S))
            h.reaction = round(float(reaction[a:b].mean()) if a < len(reaction) else 0.0, 4)
    return picks


def _select_windows(curve: np.ndarray, duration: float, target_s: float, min_s: float,
                    max_s: float, top_n: int) -> list[Highlight]:
    target_s = min(max(target_s, min_s), max_s)
    if duration <= target_s * 1.25:
        # Short input: keep it whole (no 15 s floor violation, no empty window).
        return [Highlight(0.0, duration, float(curve.mean()) if curve.size else 0.0)]
    win = max(1, int(round(target_s / HOP_S)))
    if len(curve) <= win:
        return [Highlight(0.0, min(duration, max_s), float(curve.mean()))]
    csum = np.concatenate([[0.0], np.cumsum(curve)])
    means = (csum[win:] - csum[:-win]) / win  # mean score of window starting at hop i
    order = np.argsort(means)[::-1]
    taken: list[tuple[int, int]] = []
    picks: list[Highlight] = []
    for i in order:
        i = int(i)
        if any(not (i + win <= a or i >= b) for a, b in taken):
            continue
        taken.append((i, i + win))
        start = i * HOP_S
        picks.append(Highlight(start, min(duration, start + win * HOP_S), float(means[i]),
                               livelier_than=round(float((means < means[i]).mean()), 3)))
        if len(picks) >= top_n:
            break
    return [_snap(h, curve, duration, min_s, max_s) for h in sorted(picks, key=lambda h: h.start)]


def _snap(h: Highlight, curve: np.ndarray, duration: float, min_s: float, max_s: float,
          reach_s: float = 1.5) -> Highlight:
    """Move each edge to the quietest hop within +-reach_s (avoid cutting mid-action/word)."""
    r = int(reach_s / HOP_S)

    def quiet(t: float) -> float:
        c = int(t / HOP_S)
        lo, hi = max(0, c - r), min(len(curve), c + r + 1)
        if hi <= lo:
            return t
        return (lo + int(np.argmin(curve[lo:hi]))) * HOP_S

    s, e = quiet(h.start), quiet(h.end)
    s, e = max(0.0, s), min(duration, e)
    if not (min_s <= e - s <= max_s):
        s, e = h.start, h.end
    return replace(h, start=round(s, 2), end=round(e, 2))


def find_highlights(video: Path, work_dir: Path, target_s: float = 30, min_s: float = 15,
                    max_s: float = 60, top_n: int = 1, use_motion: bool = True) -> list[Highlight]:
    info = probe(video)
    if info.duration <= min(max(target_s, min_s), max_s) * 1.25:
        return [Highlight(0.0, info.duration, 0.0)]
    react = None
    if info.has_audio:
        wav = extract_audio(video, work_dir / f"{video.stem}_hl.wav")
        curve, react = audio_curves(wav)
        wav.unlink(missing_ok=True)
    else:
        curve = np.zeros(int(info.duration / HOP_S) + 1)
    if use_motion:
        curve = 0.75 * curve + 0.25 * motion_curve(video, len(curve))
    hl = select_windows(curve, info.duration, target_s, min_s, max_s, top_n, reaction=react)
    log.info("highlights for %s: %s", video.name, hl)
    return hl


def peak_score(video: Path, work_dir: Path) -> float:
    """Single excitement number for a live segment (95th percentile of the audio curve, un-normalised)."""
    import librosa

    wav = extract_audio(video, work_dir / f"{video.stem}_peak.wav")
    y, sr = librosa.load(str(wav), sr=22050, mono=True)
    wav.unlink(missing_ok=True)
    if y.size == 0:
        return 0.0
    rms = librosa.feature.rms(y=y, hop_length=int(sr * HOP_S))[0]
    return float(np.percentile(rms, 95))


def segment_levels(video: Path, work_dir: Path) -> dict:
    """For one live buffer piece: peak loudness (95th percentile RMS), loudness per second (to line chat up
    with the stream) and how much of it is people reacting."""
    import librosa

    wav = extract_audio(video, work_dir / f"{video.stem}_lvl.wav")
    try:
        y, sr = librosa.load(str(wav), sr=22050, mono=True)
    finally:
        wav.unlink(missing_ok=True)
    if y.size == 0:
        return {"peak": 0.0, "per_s": [], "reaction": 0.0}
    rms = librosa.feature.rms(y=y, hop_length=int(sr * HOP_S))[0]
    per_s = [float(np.sqrt(np.mean(y[i:i + sr] ** 2))) for i in range(0, len(y) - sr // 2, sr)]
    n = max(1, int(len(y) / sr / HOP_S))
    return {"peak": float(np.percentile(rms, 95)), "per_s": per_s,
            "reaction": float(reaction_curve(y, sr, n).mean())}
