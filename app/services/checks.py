"""What a person should look at before a clip goes out.

These are reminders, found with simple rules and with what the AI noted when it chose the moment. They can miss things,
and they say nothing about whether something is allowed: that stays a person's decision.
"""
from __future__ import annotations

import re
import subprocess
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from app.services.scoring import sentences

LOW = 4.0  # of 10: the AI's judgement of a part
LONG_HOOK = 9  # words
LATE_S = 3.0  # nobody speaks before
FAST = 25  # letters in a second
QUIET_DB, SOFT_DB = -50.0, -34.0  # average loudness of the original
LOOSE_START = {"and", "but", "so", "because", "or", "then", "which", "also", "however", "aur", "lekin", "और", "लेकिन", "तो"}


def sound(raw: Path, start: float, duration: float) -> dict:
    """How the original sounds in this part: {"mean", "peak", "clipped"} in dB and share of samples. Empty: no sound."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(raw),
                          "-vn", "-map", "0:a:0?", "-af", "volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=120).stderr
    found = {k: float(v) for k, v in re.findall(r"(n_samples|mean_volume|max_volume|histogram_0db): (-?[\d.]+)", out)}
    if not found.get("n_samples") or "mean_volume" not in found:
        return {}
    return {"mean": found["mean_volume"], "peak": found["max_volume"],
            "clipped": round(found.get("histogram_0db", 0) / found["n_samples"], 5)}


def _has(text: str, phrase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase.lower())}(?!\w)", text.lower()) is not None


def _list(items: Iterable[str], most: int = 5) -> str:
    items = list(dict.fromkeys(items))
    return ", ".join(f"“{x}”" for x in items[:most]) + (f" and {len(items) - most} more" if len(items) > most else "")


def _speech(meta: dict, start: float, end: float) -> Iterable[tuple[str, str]]:
    heard = meta.get("words") or {}
    items: Sequence[Any] = heard.get("items") or []
    inside = [w for w in items if start <= w[0] < end]
    if not inside:
        return
    if inside[0][0] - start > LATE_S and not meta.get("tease"):
        yield "hook", f"Nobody speaks in the first {inside[0][0] - start:.0f} seconds."
    first = inside[0][2].strip(".,!?").lower()
    if first in LOOSE_START:
        yield "context", f"It starts in the middle of a thought, with “{inside[0][2]}”."
    if any(s < end - 0.3 and e > end + 0.3 for s, e, _ in sentences(items)):  # words after the clip are known
        yield "context", "It ends before the sentence does."
    unsure = [w[2] for w in inside if [w[0], w[2]] in (heard.get("unsure") or [])]
    if unsure and meta.get("captions", True):
        yield "captions", f"Check these words in the captions, they were hard to hear: {_list(unsure)}."


def brand(text: str, voice: dict) -> Iterable[tuple[str, str]]:
    if found := [w for w in voice.get("avoid") or [] if w and _has(text, w)]:
        yield "brand", f"This brand avoids {_list(found)}."


def find(meta: dict, *, start: float, end: float, title: str, copy: dict | None = None, voice: dict | None = None,
         older_look: bool = False, same_moment: str | None = None, same_title: bool = False,
         rights: dict | None = None, required: str = "") -> list[dict]:
    """[{"kind", "text"}], the most important first. `meta` as the engine keeps it for a finished clip. `copy`: the texts
    for the platforms. `required`: hashtags and mentions that the campaign pays for. `same_moment`: the title of another clip that shows much of this one."""
    out: list[tuple[str, str]] = []
    why, voice = meta.get("why") or {}, voice or {}
    parts = why.get("parts") or {}
    if (rights or {}).get("risk") in ("medium", "high"):
        out.append(("rights", f"The copyright risk of the original looks {rights['risk']}. {rights['reasons'][0]}"))
    platforms = {"YouTube": "youtube_description", "Instagram": "instagram", "TikTok": "tiktok", "Facebook": "facebook"}
    if missing := {name: gone for name, k in platforms.items() if copy and
                   (gone := [w for w in required.split() if not _has(copy.get(k) or "", w)])}:
        out.append(("campaign", f"The campaign only pays with {_list(w for gone in missing.values() for w in gone)} in the text. "
                                f"Missing for {', '.join(missing)}. Save the texts again to add it."))
    if why.get("flags"):
        out.append(("sensitive", f"It may need the client's consent: {', '.join(why['flags'])}."))
    if meta.get("caption_note"):
        out.append(("captions", meta["caption_note"]))
    if meta.get("caption_error"):
        out.append(("captions", f"There are no captions: {meta['caption_error']}"))
    if meta.get("llm_error"):
        out.append(("texts", f"The AI could not write the texts, so they are made from the video's title: {meta['llm_error']}"))
    shown = " ".join(str(c[2]) for c in meta.get("cues") or [])
    texts = " ".join([title, meta.get("hook_text") or "", meta.get("cover_text") or "", (copy or {}).get("instagram") or "", shown])
    out += brand(texts, voice)
    if older_look:
        out.append(("brand", "The brand was changed after this clip was made. A new version would use the changes."))
    hook = (meta.get("hook_text") or "").strip()
    if not hook:
        out.append(("hook", "It has no hook, the line of text in the first seconds."))
    elif len(hook.split()) > LONG_HOOK:
        out.append(("hook", f"The hook has {len(hook.split())} words. Up to {LONG_HOOK} can be read in time."))
    if parts.get("hook", 10) <= LOW:
        out.append(("hook", "The AI finds the first seconds weak."))
    if parts.get("context", 10) <= LOW:
        out.append(("context", "It may be hard to follow without the rest of the video."))
    if parts.get("completeness", 10) <= LOW:
        out.append(("context", "The AI thinks that the point is missing or cut off."))
    out += _speech(meta, start, end)
    if fast := [c[2] for c in meta.get("cues") or [] if c[1] > c[0] and len(c[2]) >= 12 and len(c[2]) / (c[1] - c[0]) > FAST]:
        out.append(("captions", f"Some lines are gone before they can be read: {_list(fast, 2)}."))
    heard = meta.get("sound")
    if heard is not None:
        if not heard or heard["mean"] < QUIET_DB:
            out.append(("sound", "The original has no sound here, or nearly none."))
        elif heard["mean"] < SOFT_DB:
            out.append(("sound", "The original is very quiet. It was made louder, and so was its noise."))
        elif heard["clipped"] > 0.001:
            out.append(("sound", "The original is distorted, because it was recorded too loud."))
    if same_moment is not None:
        out.append(("duplicate", f"It shows much of the same moment as “{same_moment}”."))
    if same_title:
        out.append(("duplicate", "Another clip of this client has the same title."))
    return [{"kind": k, "text": t} for k, t in out]
