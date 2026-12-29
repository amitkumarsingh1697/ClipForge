"""P-3: fonts and places of captions, other languages, and subtitle files."""
import io
import json

import httpx
import numpy as np
import pytest
from fontTools.ttLib import TTFont
from pg import database, db  # noqa: F401
from test_clip_editor import SAID, clip, heard  # noqa: F401
from test_content import boss, brand  # noqa: F401
from test_workspaces import agency, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, storage  # noqa: F401

from app.core.errors import ApiError
from app.core.fonts import check_font
from app.services import llm, subtitles, transcriber, translate, video_editor
from app.services.transcriber import FONT_FOLDER, FONTS, Word, look
from app.utils.media import run

WORDS = [Word(i * 0.4, i * 0.4 + 0.35, t) for i, t in enumerate("This is how it looks.".split())]
OSWALD = (FONT_FOLDER / "Oswald-Bold.ttf").read_bytes()


def test_subtitle_files():
    words = [Word(0.0, 0.3, "Tom"), Word(0.3, 0.6, "&"), Word(0.6, 0.7, "I."), Word(3661.5, 3661.9, "Hi")]
    cues = subtitles.cues(words, 0.25)
    assert cues == [[0.25, 1.25, "Tom & I."], [3661.75, 3662.75, "Hi"]]
    assert subtitles.srt(cues).splitlines()[:6] == \
        ["1", "00:00:00,250 --> 00:00:01,250", "Tom & I.", "", "2", "01:01:01,750 --> 01:01:02,750"]
    assert subtitles.vtt(cues).startswith("WEBVTT\n\n00:00:00.250 --> 00:00:01.250\nTom &amp; I.\n")


def picture(tmp_path, chosen, style="pop", words=WORDS):
    """One frame of black with these captions on it."""
    ass = transcriber.write_ass(words, tmp_path / "a.ass", 360, 640, look=look(chosen, "DejaVu Sans", 3), style=style)
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=black:s=360x640:d=1:r=30", "-vf",
         "null" + video_editor.captions_filter(ass), "-ss", "0.5", "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "gray", tmp_path / "f.raw"], cwd=tmp_path)
    transcriber.forget(ass)
    assert not list(tmp_path.glob("*.ass")) and not list(tmp_path.glob("*.fonts"))
    return np.fromfile(tmp_path / "f.raw", np.uint8).reshape(640, 360)


def rows(img):
    lit = np.flatnonzero(img.max(axis=1) > 128)
    return lit[0], lit[-1]


def test_every_font_and_place(tmp_path):
    seen = {key: picture(tmp_path, {"font": key}) for key in (None, *FONTS)}
    names = list(seen)
    for i, a in enumerate(names):  # a font that was not found would look like another one
        assert seen[a].any() and all((seen[a] != seen[b]).any() for b in names[:i]), a
    low, middle, top = (rows(picture(tmp_path, {"position": p})) for p in transcriber.POSITIONS)
    assert top[1] < middle[0] < 320 < middle[1] < low[0] and low[1] < 640 * 0.75
    small, large = (rows(picture(tmp_path, {"size": z, "words": 1})) for z in ("small", "large"))
    assert small[1] - small[0] < large[1] - large[0]
    assert (picture(tmp_path, {}) != picture(tmp_path, {"capitals": False})).any()
    assert (picture(tmp_path, {}, "box") != picture(tmp_path, {}, "pop")).any()


def test_letters_that_run_to_the_left_stay_in_one_piece(tmp_path):
    words = [Word(0, 0.4, "هكذا"), Word(0.4, 0.8, "تبدو")]
    text = transcriber.write_ass(words, tmp_path / "a.ass", look=look({}, "DejaVu Sans", 3)).read_text()
    assert text.count("Dialogue") == 1 and "هكذا تبدو" in text


# ---------------------------------------------------------------- translation
def test_the_ai_must_translate_every_line():
    asked = []

    def handler(request):
        asked.append(json.loads(request.content))
        lines = [{"id": 0, "text": "Namaste"}] + ([{"id": 1, "text": " duniya\n"}] if len(asked) > 1 else [])
        return httpx.Response(200, json={"message": {"content": json.dumps({"lines": lines})}})
    cfg = {"llm_provider": "ollama", "llm_base_url": "http://x", "llm_model": "m"}
    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert llm.translate(["Hello", "world"], "Hindi", cfg, client) == ["Namaste", "duniya"]
    assert len(asked) == 2 and "Hindi" in json.dumps(asked[0])


def test_what_was_translated_or_corrected_stays(monkeypatch):
    asked = []

    def fake(texts, language, cfg, client=None):
        asked.append(texts)
        return [t.upper() for t in texts]
    monkeypatch.setattr(llm, "translate", fake)
    monkeypatch.setattr(llm, "enabled", lambda cfg=None: True)
    spoken = [[1.0, 1.4, "before."], [5.0, 5.4, "in"], [5.4, 6.0, "it."], [9.0, 9.5, "after."]]
    first = translate.follow(None, spoken, "hi", 4, 8, {})
    assert asked == [["in it."]] and [w[2] for w in first["items"]] == ["IN", "IT."] and first["items"][-1][1] <= 6.0
    first["items"][0][2] = "CORRECTED"
    assert translate.follow(first, spoken, "hi", 5, 7, {}) is first
    longer = translate.follow(first, spoken, "hi", 0, 10, {})
    assert asked[1:] == [["before."], ["after."]]
    assert [w[2] for w in longer["items"]] == ["BEFORE.", "CORRECTED", "IT.", "AFTER."]
    assert translate.follow(longer, spoken, "de", 4, 8, {})["to"] == "de"


def test_a_clip_in_another_language(boss, clip, monkeypatch):
    path = f"/clips/{clip['id']}"
    from test_content import work
    srt = boss.c.get(f"/api/v1/orgs/{boss.org}{path}/subtitles")
    assert srt.status_code == 200 and "attachment" in srt.headers["content-disposition"]
    assert SAID[0] in srt.text and "-->" in srt.text
    said = boss.get(f"{path}/editing")["lines"]

    # Without an AI provider the clip says what is wrong
    boss.ok("POST", f"{path}/versions", base_version=1, captions_language="hi", zoom=False)
    work()
    now = boss.get(path)
    assert "translating" in now["note"] and boss.get(f"{path}/editing")["lines"] == said

    monkeypatch.setattr(translate, "words", lambda spoken, to, cfg: [[a, b, "नमस्ते"] for a, b, _ in spoken])
    boss.ok("POST", f"{path}/versions", base_version=2, zoom=True)
    work()
    now = boss.get(f"{path}/editing")
    assert boss.get(path)["note"] is None and now["effects"]["captions_language"] == "hi"
    assert now["lines"] and {w for x in now["lines"] for w in x["text"].split()} == {"नमस्ते"}

    # A correction is made to the translation, and the spoken words are still there
    now["lines"][0]["text"] = "ठीक किया"
    boss.ok("POST", f"{path}/versions", base_version=3, lines=now["lines"])
    work()
    assert boss.get(f"{path}/editing")["lines"][0]["text"].startswith("ठीक किया")
    versions = boss.get(f"{path}/versions")["items"]
    assert versions[0]["subtitles"] and "cues" not in versions[0]["edit_spec"]
    boss.ok("POST", f"{path}/versions", base_version=4, captions_language="spoken")
    work()
    assert boss.get(f"{path}/editing")["lines"] == said


# ---------------------------------------------------------------- own fonts
def changed(**fields):
    font = TTFont(io.BytesIO(OSWALD))
    for k, v in fields.items():
        setattr(font["OS/2"], k, v)
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()


def test_which_fonts_are_taken():
    font = check_font(OSWALD)
    names = TTFont(io.BytesIO(font.data))["name"]
    assert font.name == "Oswald" and 1.2 < font.scale < 1.5
    assert names.getDebugName(1) == transcriber.OWN_FONT and "Oswald" in names.getDebugName(0)  # the copyright stays
    for data, status in ((b"wOFF" + OSWALD[4:], 415), (b"", 415), (OSWALD[:4] + b"x" * 500, 422), (OSWALD[:9000], 422),
                         (changed(fsType=2), 422), (OSWALD + b"\0" * 3_000_000, 413)):
        with pytest.raises(ApiError) as e:
            check_font(data)
        assert e.value.status == status


def test_a_brand_has_its_own_font(boss, storage):
    from test_content import stored, work
    b = brand(boss)
    path = f"/brands/{b['id']}"

    def put(data):
        return boss.c.put(f"/api/v1/orgs/{boss.org}{path}/font", content=data, headers={"Content-Type": "font/ttf"})
    assert b["font_name"] is None
    assert code(boss("PATCH", path, base_version=1, kit={"captions": {"font": "own"}})) == (422, "invalid")
    assert code(put(b"nothing")) == (415, "unsupported_type")
    now = put(OSWALD).json()
    assert (now["font_name"], now["kit"]["captions"]["font"], now["kit_version"]) == ("Oswald", "own", 2)
    boss("POST", f"{path}/preview")
    assert work() == 1 and boss.get(path)["preview"]["status"] == "ready"
    now = boss("DELETE", f"{path}/font").json()
    assert now["font_name"] is None and now["kit"]["captions"]["font"] is None
    assert any("/font/" in k for k in stored(storage))  # the clean-up takes it later
