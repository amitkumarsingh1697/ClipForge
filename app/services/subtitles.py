"""Captions as lines that people read: for correcting them, and as subtitle files."""
from __future__ import annotations

from collections.abc import Iterable, Sequence

LINE_WORDS, LINE_CHARS, PAUSE_S = 8, 42, 0.6

# What Whisper understands well and the caption renderer can draw, by its code
LANGUAGES = {
    "en": "English", "hi": "Hindi", "bn": "Bengali", "mr": "Marathi", "ta": "Tamil", "te": "Telugu", "gu": "Gujarati",
    "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi", "ur": "Urdu", "ar": "Arabic", "cs": "Czech", "da": "Danish",
    "de": "German", "el": "Greek", "es": "Spanish", "fi": "Finnish", "fr": "French", "he": "Hebrew", "hu": "Hungarian",
    "id": "Indonesian", "it": "Italian", "ms": "Malay", "nl": "Dutch", "no": "Norwegian", "pl": "Polish",
    "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sv": "Swedish", "sw": "Swahili", "tr": "Turkish",
    "uk": "Ukrainian", "vi": "Vietnamese",
}


def lines(words: Sequence) -> list[dict]:
    """Words as [start, end, text] in groups that fit on a line and don't reach over a pause or the end of a sentence."""
    groups: list[list] = []
    for w in words:
        last = groups[-1] if groups else None
        if (last is None or len(last) >= LINE_WORDS or w[0] - last[-1][1] > PAUSE_S or last[-1][2][-1:] in ".!?।"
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


def spread(text: str, start: float, end: float) -> list[list]:
    """The words of a text over the time that it is said in. Longer words take longer to say."""
    texts = text.split()
    share, at, out = (end - start) / (sum(len(t) + 1 for t in texts) or 1), start, []
    for t in texts:
        until = at + share * (len(t) + 1)
        out.append([round(at, 3), round(until, 3), t])
        at = until
    return out


def cues(words: Iterable, shift: float = 0.0) -> list[list]:
    """Subtitles [start, end, text] of a finished clip, out of its words in their final times."""
    found = lines([[w.start + shift, w.end + shift, w.text] for w in words])
    # A line that is gone at once can't be read: it stays for a second, if there is room
    return [[round(x["start_s"], 3), round(max(x["end_s"], min(
        x["start_s"] + 1.0, found[i + 1]["start_s"] if i + 1 < len(found) else x["end_s"] + 1.0)), 3), x["text"]]
        for i, x in enumerate(found)]


def _clock(t: float, dot: str) -> str:
    ms = round(max(0.0, t) * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{dot}{ms % 1000:03d}"


def srt(found: Sequence) -> str:
    return "".join(f"{i}\n{_clock(a, ',')} --> {_clock(b, ',')}\n{text}\n\n" for i, (a, b, text) in enumerate(found, 1))


def vtt(found: Sequence) -> str:
    def safe(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return "WEBVTT\n\n" + "".join(f"{_clock(a, '.')} --> {_clock(b, '.')}\n{safe(text)}\n\n" for a, b, text in found)
