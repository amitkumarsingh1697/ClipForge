"""faster-whisper implementation + caption file generation.

FIXES vs the spec:
  * Gameplay audio is mostly gunfire, engines and music. Plain Whisper on that audio
    hallucinates captions ("Thanks for watching!"). Audio is band-passed to the
    voice range and denoised first, Whisper's VAD filter is on, and segments
    with high no_speech probability or low confidence are dropped. A clip with
    no real speech simply gets no captions instead of nonsense.
  * The spec generated a sentence-level .srt, which renders as small 2-line
    blocks. Shorts captions are short, big, centred word groups, so word
    timestamps are used to write an .ass file with 1080x1920 styling placed
    above the Shorts/Reels UI.
  * The model is loaded once per worker process, not once per job.
"""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.utils.media import extract_audio

log = logging.getLogger(__name__)

HALLUCINATIONS = {
    "thanks for watching", "thank you for watching", "please subscribe", "subscribe",
    "thank you", "you", "bye", "music",
}


@dataclass
class Word:
    start: float
    end: float
    text: str
    unsure: bool = False  # it was hard to hear


@lru_cache(maxsize=1)
def _model(name: str, device: str, compute_type: str):
    from faster_whisper import WhisperModel

    log.info("loading whisper model %s on %s", name, device)
    return WhisperModel(name, device=device, compute_type=compute_type)


def transcribe_words(video: Path, work_dir: Path, start: float, duration: float, model: str = "small",
                     device: str = "auto", compute_type: str = "int8", language: str | None = None) -> list[Word]:
    wav = extract_audio(video, work_dir / f"{video.stem}_{int(start*1000)}_speech.wav", start=start,
                        duration=duration, sr=16000, speech_filter=True)
    try:
        segments, _info = _model(model, device, compute_type).transcribe(
            str(wav), language=language, vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400},
            word_timestamps=True, condition_on_previous_text=False, beam_size=5,
        )
        return filter_words(segments)
    finally:
        wav.unlink(missing_ok=True)


def filter_words(segments) -> list[Word]:
    words: list[Word] = []
    for seg in segments:
        text = (seg.text or "").strip().lower().strip(".!? ")
        if seg.no_speech_prob > 0.6 or seg.avg_logprob < -1.0 or text in HALLUCINATIONS:
            continue
        for w in seg.words or []:
            sure = getattr(w, "probability", 1.0)
            if sure < 0.3 or not w.word.strip():
                continue
            words.append(Word(float(w.start), float(w.end), w.word.strip(), sure < 0.5))
    return words


def _ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


CAPTION_STYLES = ("pop", "box", "classic", "minimal", "none")
FONT_FOLDER = Path(__file__).parent.parent / "assets" / "fonts"
# key: (name, family, file, whether that file is the family's bold weight, size next to the standard font)
FONTS = {
    "montserrat": ("Montserrat", "Montserrat ExtraBold", "Montserrat-ExtraBold.ttf", False, 1.2),
    "poppins": ("Poppins", "Poppins", "Poppins-Bold.ttf", True, 1.35),
    "anton": ("Anton", "Anton", "Anton-Regular.ttf", False, 1.35),
    "bebas_neue": ("Bebas Neue", "Bebas Neue", "BebasNeue-Regular.ttf", False, 1.35),
    "archivo_black": ("Archivo Black", "Archivo Black", "ArchivoBlack-Regular.ttf", False, 1.1),
    "oswald": ("Oswald", "Oswald", "Oswald-Bold.ttf", True, 1.35),
    "bangers": ("Bangers", "Bangers", "Bangers-Regular.ttf", False, 1.5),
}
OWN_FONT = "Brand Font"  # the family that app.core.fonts gives to a font that somebody uploaded
POSITIONS = ("lower", "middle", "top")
SIZES = {"small": 0.8, "normal": 1.0, "large": 1.2}


@dataclass(frozen=True)
class Look:
    """How a brand's captions look, apart from the style and the colours of single words."""
    family: str = "DejaVu Sans"
    file: Path | None = None  # None: a font of the computer
    bold: bool = True
    position: str = "lower"
    size: float = 1.0
    capitals: bool = True
    scale: float = 1.0  # of the font: some have small letters for their size
    words: int = 3
    color: str = "#FFFFFF"


def look(chosen: dict, family: str, words: int) -> Look:
    """`chosen` as in settings.json or a brand kit; what it leaves out stays as in `family` and `words`."""
    file, bold, scale = None, True, 1.0
    if chosen.get("font") == "own" and chosen.get("font_file"):
        family, file, bold = OWN_FONT, Path(chosen["font_file"]), False
        scale = float(chosen.get("font_scale") or 1.0)
    elif chosen.get("font") in FONTS:
        _, family, name, bold, scale = FONTS[chosen["font"]]
        file = FONT_FOLDER / name
    return Look(family, file, bold, chosen["position"] if chosen.get("position") in POSITIONS else "lower",
                SIZES.get(chosen.get("size") or "", 1.0), chosen.get("capitals") is not False, scale,
                max(1, min(6, int(chosen.get("words") or words))), chosen.get("color") or "#FFFFFF")


def _right_to_left(text: str) -> bool:
    return any("\u0590" <= c <= "\u08ff" for c in text)


def _bgr(hex_rgb: str) -> str:
    h = hex_rgb.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _readable_on(hex_rgb: str) -> str:
    """Black or white, whichever can be read on this colour."""
    r, g, b = (int(hex_rgb.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return "#000000" if 0.299 * r + 0.587 * g + 0.114 * b > 140 else "#FFFFFF"


def _wrap_hook(text: str, max_chars: int) -> str:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > max_chars:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return "\\N".join(lines[:3])


def write_ass(words: list[Word], dst: Path, width: int = 1080, height: int = 1920,
              look: Look = Look(), style: str = "pop",
              hook: str | None = None, hook_seconds: float = 3.0,
              keywords: set[str] | None = None, highlight: str = "#FFE600",
              keyword_color: str = "#3DFF7A", animate_hook: bool = True,
              hook_scale: float = 1.0, watermark: str | None = None,
              labels: list[tuple[float, float, str]] | None = None, hook_look: str = "box",
              hook_highlight: str | None = None,
              hook_colors: tuple[str, str] = ("#000000", "#FFFFFF"), logo: bool = False) -> Path | None:
    """Short-form captions + optional hook title. Returns None if there is nothing to draw.

    Styles (what viral clip tools use):
      pop      word-by-word: the group stays on screen, the spoken word turns
               yellow and pops; keywords are green (OpusClip/Submagic look)
      box      word groups in which the spoken word is on a box of the highlight colour
      classic  big white word groups with a thick outline
      minimal  smaller sentence-case text on a dark box
      none     no captions (hook title still drawn if given)
    hook_look: "box" = text on a box in hook_colors (text, box), black on white by default; "thumb" = thumbnail text: big white
    capitals with a thick black outline, hook_highlight (one word) in the highlight colour.
    Vertical clips keep captions above the Shorts/Reels buttons; other shapes sit near the bottom.
    """
    style = style if style in CAPTION_STYLES else "pop"
    if style == "none":
        words = []
    if not words and not hook and not watermark and not labels:
        return None
    vertical = height > width * 1.5
    font, bold, words_per_line = look.family, -1 if look.bold else 0, look.words
    base = int(min(width, height) * (0.065 if style == "minimal" else 0.09) * look.size * look.scale)
    # Lower: above the buttons and texts of the apps. Top: below the hook
    where, margin_v = {"lower": (2, int(height * (0.28 if vertical else 0.10))), "middle": (5, 0),
                       "top": (8, int(height * (0.27 if vertical else 0.25)))}[look.position]
    hook_size = int(min(width, height) * 0.08 * hook_scale * look.scale)
    hook_top = int(height * (0.12 if vertical else 0.06))
    if logo and not vertical:  # the logo is in the top left corner (video_editor.render_clip); in 9:16 there is room
        hook_top = int(height * 0.04) + min(width, height) // 9 + 40
    hl, kw, plain = _bgr(highlight), _bgr(keyword_color), _bgr(look.color)
    hook_text, hook_box = (_bgr(c) for c in hook_colors)
    keywords = {k.lower().strip(".,!?") for k in (keywords or set())}
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{base},{plain},&H0000FFFF,&H00000000,&H80000000,{bold},0,0,0,100,100,0,0,1,7,3,{where},60,60,{margin_v},1
Style: Min,{font},{base},{plain},{plain},&H00000000,&H99000000,{bold},0,0,0,100,100,0,0,3,14,0,{where},80,80,{margin_v},1
Style: Spot,{font},{base},{_bgr(_readable_on(highlight))},&H00000000,{hl},{hl},{bold},0,0,0,100,100,0,0,3,{max(8, base // 9)},0,{where},60,60,{margin_v},1
Style: Mark,{font},{int(min(width, height) * 0.036)},&H50FFFFFF,&H50FFFFFF,&H90000000,&H00000000,{bold},0,0,0,100,100,0,0,1,2,0,9,40,40,{int(height * 0.04)},1
Style: Tag,{font},{int(min(width, height) * 0.06)},&H00000000,&H00000000,&H0000E6FF,&H0000E6FF,{bold},0,0,0,100,100,0,0,3,16,0,8,70,70,{hook_top},1
Style: Hook,{font},{hook_size},{hook_text},{hook_text},{hook_box},{hook_box},{bold},0,0,0,100,100,0,0,3,22,0,8,70,70,{hook_top},1
Style: Thumb,{font},{int(hook_size * 1.15)},&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,{bold},0,0,0,100,100,0,0,1,{max(6, int(hook_size * 0.12))},{max(3, int(hook_size * 0.06))},8,60,60,{int(height * (0.10 if vertical else 0.06))},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if watermark:
        lines.append(f"Dialogue: 2,{_ts(0)},9:59:59.00,Mark,,0,0,0,,{_esc(watermark)[:40]}")
    if hook and hook_look == "thumb":
        h = _wrap_hook(_esc(hook.upper()), int((14 if vertical else 26) / max(hook_scale, 0.5)) + 2)
        hw = (hook_highlight or "").upper().strip(".,!?\"' ")
        if hw:
            import re

            h = re.sub(rf"(?:^|(?<=\s)|(?<=\\N)){re.escape(_esc(hw))}(?![\w'])",
                       lambda m: f"{{\\c{hl}&}}{m.group(0)}{{\\c&H00FFFFFF&}}", h, count=1)
        lines.append(f"Dialogue: 1,{_ts(0)},{_ts(hook_seconds)},Thumb,,0,0,0,,{h}")
    elif hook:
        h = _wrap_hook(_esc(hook), int((18 if vertical else 32) / max(hook_scale, 0.5)) + 2)
        anim = "{\\fad(150,250)\\t(0,200,\\fscx105\\fscy105)\\t(200,400,\\fscx100\\fscy100)}" if animate_hook else ""
        lines.append(f"Dialogue: 1,{_ts(0)},{_ts(hook_seconds)},Hook,,0,0,0,,{anim}{h}")
    for a, b, text in labels or []:
        lines.append(f"Dialogue: 3,{_ts(a)},{_ts(b)},Tag,,0,0,0,,{{\\fad(80,120)}}{_esc(text)}")
    for i in range(0, len(words), words_per_line):
        group = words[i:i + words_per_line]
        g_start = group[0].start
        g_next = words[i + words_per_line].start if i + words_per_line < len(words) else group[-1].end + 0.4
        g_end = min(max(group[-1].end, g_start + 0.4), g_next)
        if style == "minimal":
            text = " ".join(_esc(w.text) for w in group)
            lines.append(f"Dialogue: 0,{_ts(g_start)},{_ts(g_end)},Min,,0,0,0,,{text}")
            continue
        shown = [_esc(w.text).upper() if look.capitals else _esc(w.text) for w in group]
        # Letters that run to the left get mixed up when a colour starts in the middle of a line
        if style == "classic" or _right_to_left(" ".join(shown)):
            lines.append(f"Dialogue: 0,{_ts(g_start)},{_ts(g_end)},Cap,,0,0,0,,{{\\fad(60,60)}}{' '.join(shown)}")
            continue
        # pop and box: one event per spoken word, the group visible throughout
        for j, w in enumerate(group):
            w_start = g_start if j == 0 else w.start
            w_end = group[j + 1].start if j + 1 < len(group) else g_end
            if w_end <= w_start:
                continue
            parts = []
            for k, (other, t) in enumerate(zip(group, shown, strict=True)):
                is_kw = other.text.lower().strip(".,!?") in keywords
                if k == j and style == "box":
                    parts.append(f"{{\\rSpot}}{t}{{\\rCap}}")
                elif k == j:
                    parts.append(f"{{\\c{hl}&\\t(0,90,\\fscx118\\fscy118)\\t(90,180,\\fscx100\\fscy100)}}{t}"
                                 f"{{\\c{plain}&\\fscx100\\fscy100}}")
                elif is_kw:
                    parts.append(f"{{\\c{kw}&}}{t}{{\\c{plain}&}}")
                else:
                    parts.append(t)
            lines.append(f"Dialogue: 0,{_ts(w_start)},{_ts(w_end)},Cap,,0,0,0,,{' '.join(parts)}")
    dst.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    if look.file:  # ffmpeg reads it from a folder next to the captions (video_editor.captions_filter)
        folder = font_folder(dst)
        folder.mkdir(exist_ok=True)
        shutil.copyfile(look.file, folder / look.file.name)
    return dst


def font_folder(ass: Path) -> Path:
    return ass.with_suffix(".fonts")


def forget(ass: Path | None) -> None:
    """Deletes a captions file and its font."""
    if ass:
        ass.unlink(missing_ok=True)
        shutil.rmtree(font_folder(ass), ignore_errors=True)
