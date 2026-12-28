"""The spoken words of a clip as lines that a person can correct.

The engine keeps words as [start, end, text] in seconds of the original video, so they stay right when the clip is
trimmed. People read and correct lines. A line that keeps its number of words keeps the time of each word.
"""
from __future__ import annotations

from collections.abc import Iterable

LINE_WORDS, LINE_CHARS, PAUSE_S = 8, 42, 0.6


def lines(words: list) -> list[dict]:
    groups: list[list] = []
    for w in words:
        last = groups[-1] if groups else None
        if (last is None or len(last) >= LINE_WORDS or w[0] - last[-1][1] > PAUSE_S or last[-1][2][-1:] in ".!?"
                or len(" ".join(x[2] for x in last)) + 1 + len(w[2]) > LINE_CHARS):
            groups.append([w])
        else:
            last.append(w)
    out = []
    for i, g in enumerate(groups):
        end = max(g[-1][1], g[0][0] + 0.1)
        if i + 1 < len(groups):
            end = min(end, groups[i + 1][0][0])
        out.append({"start_s": g[0][0], "end_s": end, "text": " ".join(x[2] for x in g)})
    return out


def words(kept: list, corrected: Iterable[dict]) -> list:
    out = []
    for line in corrected:
        start, end, texts = line["start_s"], line["end_s"], line["text"].split()
        spoken = [w for w in kept if start - 0.001 <= w[0] < end]
        if len(spoken) == len(texts):
            out += [[w[0], w[1], t] for w, t in zip(spoken, texts, strict=True)]
            continue
        # Longer words take longer to say
        share, at = (end - start) / (sum(len(t) + 1 for t in texts) or 1), start
        for t in texts:
            until = at + share * (len(t) + 1)
            out.append([round(at, 3), round(until, 3), t])
            at = until
    return out
