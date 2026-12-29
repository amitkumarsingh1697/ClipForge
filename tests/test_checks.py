"""P-5: what to look at before a clip goes out, brand voice, and templates."""
import subprocess

import pytest
from pg import database, db  # noqa: F401
from test_clip_editor import clip, heard  # noqa: F401
from test_content import FAST, boss, brand, project, uploaded, work  # noqa: F401
from test_workspaces import agency, client, person  # noqa: F401
from web import api, browser, code, outbox, s3_server, storage  # noqa: F401

from app.services import checks, seo

GOOD = {"hook_text": "He did not expect this", "sound": {"mean": -18, "peak": -1, "clipped": 0},
        "words": {"items": [[10.2, 10.6, "Watch"], [10.7, 11.0, "this."]]}, "cues": [[0.2, 1.2, "Watch this."]]}


def found(meta, **more):
    out = checks.find(GOOD | meta, **({"start": 10, "end": 30, "title": "A title"} | more))
    return [(c["kind"], c["text"]) for c in out]


def test_a_good_clip_has_nothing_to_check():
    assert found({}) == [] and found({}, voice={"avoid": ["cheap"], "cta": "Book now"}) == []


@pytest.mark.parametrize("meta, more, kind, text", [
    ({"why": {"flags": ["medical claim"]}}, {}, "sensitive", "medical claim"),
    ({"why": {"parts": {"hook": 3}}}, {}, "hook", "weak"),
    ({"why": {"parts": {"context": 2}}}, {}, "context", "without the rest"),
    ({"why": {"parts": {"completeness": 0}}}, {}, "context", "cut off"),
    ({"hook_text": None}, {}, "hook", "no hook"),
    ({"hook_text": "one two three four five six seven eight nine ten"}, {}, "hook", "10 words"),
    ({"llm_error": "no key"}, {}, "texts", "no key"),
    ({"caption_note": "Not translated"}, {}, "captions", "Not translated"),
    ({"words": {"items": [[16, 17, "Late."]]}}, {}, "hook", "first 6 seconds"),
    ({"words": {"items": [[10, 11, "But"], [11, 12, "no."]]}}, {}, "context", "“But”"),
    ({"words": {"items": [[10, 11, "It"], [29, 29.8, "goes"], [30, 31, "on."]]}}, {}, "context", "before the sentence"),
    ({"words": {"items": [[10, 11, "Kay"]], "unsure": [[10, "Kay"], [5, "Out"]]}}, {}, "captions", "“Kay”."),
    ({"cues": [[0, 0.5, "far too many letters for this"]]}, {}, "captions", "before they can be read"),
    ({"sound": {}}, {}, "sound", "no sound"), ({"sound": {"mean": -40, "clipped": 0}}, {}, "sound", "very quiet"),
    ({"sound": {"mean": -5, "clipped": 0.02}}, {}, "sound", "distorted"),
    ({}, {"voice": {"avoid": ["TITLE", "tit"]}}, "brand", "“TITLE”."), ({}, {"older_look": True}, "brand", "was changed"),
    ({}, {"same_moment": "Other"}, "duplicate", "“Other”"), ({}, {"same_title": True}, "duplicate", "same title")])
def test_each_reminder(meta, more, kind, text):
    out = found(meta, **more)
    assert len(out) == 1 and out[0][0] == kind and text in out[0][1], out


def test_a_corrected_word_is_no_longer_unsure():
    assert found({"words": {"items": [[10, 11, "Kai"]], "unsure": [[10, "Kay"]]}}) == []


@pytest.mark.parametrize("source, ok", [
    ("sine=440:d=3,volume=0.2", lambda s: -45 < s["mean"] < -10 and s["clipped"] == 0),
    ("sine=440:d=3,volume=40dB", lambda s: s["clipped"] > 0.1), ("anullsrc=d=3", lambda s: s["mean"] < -80)])
def test_the_sound_is_measured(tmp_path, source, ok):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, str(tmp_path / "a.wav")], check=True)
    assert ok(checks.sound(tmp_path / "a.wav", 0.5, 2))


def test_a_video_without_sound(tmp_path):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=d=1:s=64x64", str(tmp_path / "a.mp4")], check=True)
    assert checks.sound(tmp_path / "a.mp4", 0, 1) == {}


def test_the_call_to_action_ends_the_texts():
    same = dict(title="T", hook="H", caption="Would you?", search_phrases=[], tags=["#a"])
    assert "\n\nBook a demo\n\n#a" in seo.short_caption(**same, max_tags=3, cta="Book a demo")
    assert seo.short_caption(**same, max_tags=3, custom="Please book a demo.", cta="Book a demo").count("ook a demo") == 1
    text = seo.youtube_description(**same, summary=None, cta="Book a demo")
    assert "Would you?\nBook a demo" in text and "🔔" not in text and "🔔" in seo.youtube_description(**same, summary=None)


def test_voice_reaches_the_ai():
    from types import SimpleNamespace

    from app.modules.brands import service
    prefs = service.preferences(SimpleNamespace(kit={}, voice={
        "industry": "Dental care", "prefer": ["SmileCo"], "avoid": ["cheap"], "rules": ["No promises"], "cta": "Book now"}))
    for part in ("Industry: Dental care", "SmileCo", "Never use these words: cheap", "Rule: No promises"):
        assert part in prefs["brand_notes"]
    assert prefs["cta"] == "Book now"


def test_checks_of_a_clip(boss, clip):
    path = f"/clips/{clip['id']}/checks"
    first = boss.get(path)
    assert first["version"] == 1 and all(c["text"] for c in first["items"])
    kinds = {c["kind"] for c in first["items"]}
    assert "duplicate" not in kinds
    b = boss.get(f"/clients/{boss.client}/brands")["items"][0]
    word = boss.get(f"/clips/{clip['id']}/editing")["lines"][0]["text"].split()[0].strip(".,")
    boss.ok("PATCH", f"/brands/{b['id']}", base_version=b["kit_version"], voice={"avoid": [word], "cta": "Book a demo"})
    texts = [c["text"] for c in boss.get(path)["items"] if c["kind"] == "brand"]
    assert any(word in t for t in texts) and any("was changed" in t for t in texts)
    boss.ok("POST", f"/clips/{clip['id']}/versions", base_version=1, caption="New words")
    assert "Book a demo" in boss.get(f"/clips/{clip['id']}/versions")["items"][0]["copy"]["instagram"]


def test_templates(boss, agency):
    built_in = boss.get("/templates")["items"]
    assert len(built_in) == 8 and all(t["built_in"] and t["options"]["ranking"] for t in built_in)
    other = client(boss, "Other", rights_attested=True)
    mine = boss.ok("POST", "/templates", name="Fast cuts", client_id=boss.client, options={"clips": 2, "brief": "Short"})
    shared = boss.ok("POST", "/templates", name="Fast cuts", about="For all")
    assert code(boss("POST", "/templates", name="Fast cuts")) == (409, "name_taken")
    assert [t["id"] for t in boss.get(f"/templates?client_id={other}")["items"][:-8]] == [shared["id"]]
    changed = boss.ok("PUT", f"/templates/{mine['id']}", name="Slow", client_id=boss.client, options={"clips": 3})
    assert changed["options"]["clips"] == 3 and changed["options"]["brief"] is None
    assert code(boss("PUT", "/templates/podcast", name="Mine"))[0] == 422
    assert len(agency("else").get("/templates")["items"]) == 8
    assert boss("DELETE", f"/templates/{mine['id']}").status_code == 204
    assert code(boss("DELETE", f"/templates/{mine['id']}")) == (404, "not_found")
