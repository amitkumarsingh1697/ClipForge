"""Captions in another language than the one that is spoken. Each sentence keeps its time."""
from __future__ import annotations

from app.services import llm, scoring
from app.services.subtitles import LANGUAGES, spread


def words(spoken: list, to: str, cfg: dict) -> list:
    """Words as [start, end, text], translated sentence by sentence. Raises llm.LLMError when no AI can do it."""
    said = scoring.sentences(spoken)
    if not said:
        return []
    if not llm.enabled(cfg):
        raise llm.LLMError("translating needs an AI provider, and none is set up")
    texts = llm.translate([text for _, _, text in said], LANGUAGES[to], cfg)
    return [w for (a, b, _), text in zip(said, texts, strict=True) for w in spread(text, a, b)]


def follow(kept: dict | None, spoken: list, to: str, start: float, end: float, cfg: dict) -> dict:
    """The translation of a clip from `start` to `end`. What was translated or corrected before stays as it is."""
    if not kept or kept.get("to") != to:
        kept = {"to": to, "from": start, "until": start, "items": []}
    a, b = kept["from"], kept["until"]
    if a <= start + 0.01 and end - 0.01 <= b:
        return kept
    if a < b and a < end and start < b:
        before = [w for w in spoken if start - 0.01 <= w[0] < a]
        after = [w for w in spoken if b <= w[0] < end]
        return {"to": to, "from": min(a, start), "until": max(b, end),
                "items": words(before, to, cfg) + kept["items"] + words(after, to, cfg)}
    return {"to": to, "from": start, "until": end,
            "items": words([w for w in spoken if start - 0.01 <= w[0] < end], to, cfg)}
