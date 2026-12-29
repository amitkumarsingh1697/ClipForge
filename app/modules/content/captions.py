"""The spoken words of a clip as lines that a person can correct.

The engine keeps words as [start, end, text] in seconds of the original video, so they stay right when the clip is
trimmed. People read and correct lines. A line that keeps its number of words keeps the time of each word.
"""
from __future__ import annotations

from collections.abc import Iterable

from app.services.subtitles import lines, spread

__all__ = ["lines", "words"]


def words(kept: list, corrected: Iterable[dict]) -> list:
    out = []
    for line in corrected:
        start, end, texts = line["start_s"], line["end_s"], line["text"].split()
        spoken = [w for w in kept if start - 0.001 <= w[0] < end]
        if len(spoken) == len(texts):
            out += [[w[0], w[1], t] for w, t in zip(spoken, texts, strict=True)]
            continue
        out += spread(line["text"], start, end)
    return out
