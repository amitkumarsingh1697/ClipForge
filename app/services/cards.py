"""A quote as a picture in the look of a brand, for feeds (4:5)."""
from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np

from app.config import get_settings
from app.services import transcriber, video_editor
from app.utils import runtime_settings

W, H = 1080, 1350


def _rgb(color: str) -> np.ndarray:
    return np.array([int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)], float)


def quote_card(dst: Path, quote: str, by: str = "") -> Path:
    """Drawn with the fonts and by the program that also draw the captions, so every language works here too."""
    rs = runtime_settings.load()
    brand, look = runtime_settings.brand(rs), runtime_settings.caption_look(rs)
    temp = get_settings().temp_dir
    # Dark, with a glow in the brand's colour from the lower corner
    y, x = np.mgrid[0:H, 0:W]
    glow = np.exp(-(((x / W - 1.0) / 0.9) ** 2 + ((y / H - 1.05) / 0.7) ** 2))[..., None]
    picture = np.array([18, 18, 24]) + glow * (_rgb(brand["highlight"]) * 0.34)
    picture += np.random.default_rng(1).uniform(-0.7, 0.7, (H, W, 1))  # without it the glow has visible steps
    still = temp / f"{dst.stem}_bg.png"
    cv2.imwrite(str(still), np.clip(picture, 0, 255)[..., ::-1].astype("uint8"))

    size = int((104 if len(quote) < 50 else 84 if len(quote) < 100 else 66 if len(quote) < 160 else 56) * min(look.scale, 1.25))
    bold, tone = -1 if look.bold else 0, transcriber._bgr
    ass = temp / f"{dst.stem}.ass"
    ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Quote,{look.family},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,{bold},0,0,0,100,100,0,0,1,0,0,4,130,90,0,1
Style: By,{look.family},{int(40 * min(look.scale, 1.25))},{tone(brand["highlight"])},&H00FFFFFF,&H00000000,&H00000000,{bold},0,0,0,100,100,0,0,1,0,0,1,130,90,110,1
Style: Bar,{look.family},20,{tone(brand["highlight"])},&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:09.00,Bar,,0,0,0,,{{\\pos(80,{H // 2 - 230})\\p1}}m 0 0 l 10 0 10 460 0 460{{\\p0}}
Dialogue: 1,0:00:00.00,0:00:09.00,Quote,,0,0,0,,{transcriber._esc(" ".join(quote.split()))}
""" + (f"Dialogue: 1,0:00:00.00,0:00:09.00,By,,0,0,0,,{transcriber._esc(' '.join(by.split()))}\n" if by else ""), encoding="utf-8")
    if look.file:
        transcriber.font_folder(ass).mkdir(exist_ok=True)
        shutil.copyfile(look.file, transcriber.font_folder(ass) / look.file.name)
    logo = brand["logo"]
    graph = "[0:v]null" + video_editor.captions_filter(ass) + "[t]"
    if logo:
        graph += ";[1:v]scale=300:120:force_original_aspect_ratio=decrease[l];[t][l]overlay=80:80[t2]"
    video_editor.run(["ffmpeg", "-y", "-v", "error", "-i", still, *(["-i", logo] if logo else []), "-filter_complex", graph,
                      "-map", "[t2]" if logo else "[t]", "-frames:v", "1", "-q:v", "2", dst], cwd=ass.parent)
    transcriber.forget(ass)
    return dst
