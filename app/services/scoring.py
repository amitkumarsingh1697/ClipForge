"""What makes a moment good, and why it was chosen.

A strategy says what the clips are for. It gives the AI its focus, and it weighs the five parts of the AI's judgement into
one score, so the same judgement counts differently for a lesson than for a gaming clip. Nothing here predicts views:
the score orders the moments of one video.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

PARTS = ("relevance", "engagement", "completeness", "hook", "context")
FLAGS = ("violence", "strong language", "sexual content", "medical claim", "financial claim", "politics",
         "private information", "accusation", "children")
PLATFORMS = ("youtube", "instagram", "tiktok", "facebook", "linkedin")


@dataclass(frozen=True)
class Strategy:
    focus: str
    weights: tuple[int, int, int, int, int]  # in the order of PARTS
    reads: bool = False  # the best moments are in what is said: read the whole video, don't start from the loud parts


STRATEGIES = {
    "engagement": Strategy("strong hooks, funny or surprising lines, reactions and clear payoffs", (1, 3, 2, 3, 1)),
    "entertainment": Strategy("jokes, banter, surprise and strong emotion that work without knowing the video",
                              (1, 4, 2, 2, 1)),
    "gaming": Strategy("great plays, fails, close calls and the players' reactions to them", (1, 4, 2, 2, 1)),
    "educational": Strategy("one useful idea, tip or answer that is explained completely and can be used at once",
                            (3, 1, 3, 1, 2), True),
    "storytelling": Strategy("a small story with a beginning, a turn and an ending", (1, 2, 4, 2, 1), True),
    "thought_leadership": Strategy("a clear, original opinion of an expert, with the reason behind it",
                                   (3, 1, 3, 2, 1), True),
    "promotional": Strategy("a concrete benefit, result or customer's words about the product or service",
                            (3, 1, 2, 2, 2), True),
    "podcast": Strategy("an exchange or a statement that people would quote, with its point included",
                        (1, 3, 3, 2, 1), True),
    "interview": Strategy("a short question with its complete and interesting answer", (2, 2, 3, 1, 2), True)}
DEFAULT = "engagement"


def _part(v: Any) -> float | None:
    try:
        return round(max(0.0, min(10.0, float(v))), 1)
    except (TypeError, ValueError):
        return None


def _text(v: Any, limit: int) -> str:
    return " ".join(str(v or "").split())[:limit] if isinstance(v, str) else ""


def verdict(item: Any, strategy: str = DEFAULT) -> dict | None:
    """The AI's judgement of one moment, with everything unknown or out of range left out. None: not usable."""
    if not isinstance(item, dict):
        return None
    given = item.get("scores") if isinstance(item.get("scores"), dict) else {}
    parts = {p: v for p in PARTS if (v := _part(given.get(p))) is not None}
    weight = dict(zip(PARTS, STRATEGIES[strategy].weights, strict=True))
    if parts:
        score = sum(weight[p] * v for p, v in parts.items()) / sum(weight[p] for p in parts)
    else:  # small models give one number only
        score = _part(item.get("score"))
    if score is None:
        return None
    flags = item.get("flags") if isinstance(item.get("flags"), list) else []
    platform, sure = str(item.get("platform") or "").lower(), str(item.get("confidence") or "").lower()
    return {"score": round(score, 1), "parts": parts, "reason": _text(item.get("reason"), 240),
            "audience": _text(item.get("audience"), 80), "platform": platform if platform in PLATFORMS else None,
            "confidence": sure if sure in ("low", "medium", "high") else None,
            "flags": [f for f in FLAGS if f in {str(x).lower().replace("_", " ") for x in flags}]}


# ---------------------------------------------------------------- sentences
Said = Sequence[Any]  # (start, end, text)
PAUSE_S = 0.9
LONGEST_S = 20.0  # speech recognition sometimes leaves out all full stops


def sentences(words: Sequence[Said]) -> list[tuple[float, float, str]]:
    out: list[tuple[float, float, str]] = []
    now: list[Said] = []
    for i, w in enumerate(words):
        now.append(w)
        last = i + 1 == len(words)
        pause = 0.0 if last else words[i + 1][0] - w[1]
        if (last or w[2].rstrip("\"'”’)").endswith((".", "?", "!", "…")) or pause >= PAUSE_S
                or pause >= 0.25 and w[1] - now[0][0] >= LONGEST_S):
            out.append((now[0][0], w[1], " ".join(x[2] for x in now)))
            now = []
    return out


def finish_sentences(words: Sequence[Said], start: float, end: float, heard: tuple[float, float], shortest: float,
                     longest: float, reach: float = 4.0) -> tuple[float, float]:
    """Move the cuts so that they don't fall into a sentence, when a better place is near. `heard`: the part of the video
    that was listened to. A sentence at its edge may go on outside, so its end is not trusted."""
    a, b = start, end
    said = sentences(words)
    for s, e, _ in said:
        if s < start < e:
            known = s > heard[0] + 0.5
            following = next((x for x, _, _ in said if x >= e), None)
            if known and start - s <= reach:
                a = max(heard[0], s - 0.15)
            elif following is not None and following - start <= reach:
                a = max(start, following - 0.15)
        if s < end < e:
            if e < heard[1] - 0.5 and e - end <= reach:
                b = min(heard[1], e + 0.25)
            elif end - s <= reach:
                before = max((y for _, y, _ in said if y <= s), default=None)
                b = min(s, before + 0.25) if before is not None else b
    return (round(a, 2), round(b, 2)) if shortest <= b - a <= longest else (start, end)


def fit(said: Sequence[tuple[float, float, str]], start: float, end: float, shortest: float, longest: float
        ) -> tuple[float, float] | None:
    """The whole sentences that a proposed moment covers, as long as a clip may be."""
    first = min(range(len(said)), key=lambda i: abs(said[i][0] - start))
    last = first
    while last + 1 < len(said) and said[last + 1][1] <= end + 1.0:
        last += 1
    while last + 1 < len(said) and said[last][1] - said[first][0] < shortest:
        last += 1
    while last > first and said[last][1] - said[first][0] > longest - 0.5:
        last -= 1
    a, b = said[first][0], said[last][1]
    if not shortest <= b - a <= longest - 0.4:
        return None
    following = said[last + 1][0] if last + 1 < len(said) else b + 0.25
    return round(max(0.0, a - 0.15), 2), round(b + max(0.0, min(0.25, following - b)), 2)
