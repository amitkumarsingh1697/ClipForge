"""P-4: how moments are judged, where they are cut, and what is remembered about the choice."""
import json
from typing import get_args

import pytest

import httpx

from app import pipeline
from app.modules.brands.schemas import Ranking
from app.services import llm, scoring, transcriber
from app.utils import runtime_settings
from app.utils.job_store import get_store

CFG = {**runtime_settings.DEFAULTS, "llm_provider": "ollama", "llm_model": "m"}


def answers(monkeypatch, *replies):
    """The model's answers, one after another. Returns what it was asked."""
    asked, left = [], list(replies)

    def chat(system, user, cfg=None, client=None, check=None, **kw):
        asked.append((system, user))
        d = left.pop(0)
        if check:
            check(d)
        return d
    monkeypatch.setattr(llm, "chat_json", chat)
    return asked


def test_the_same_judgement_counts_differently():
    item = {"scores": {"relevance": 9, "engagement": 2, "completeness": 9, "hook": 2, "context": 9}}
    lesson, game = (scoring.verdict(item, s)["score"] for s in ("educational", "gaming"))
    assert lesson > 7 > 5 > game
    assert set(get_args(Ranking)) == set(scoring.STRATEGIES)


def test_only_known_things_are_kept_from_the_ai():
    v = scoring.verdict({"scores": {"hook": 99, "engagement": "7", "relevance": "x", "luck": 3}, "platform": "MySpace",
                         "confidence": "HIGH", "flags": ["Medical_claim", "bad vibes"], "reason": "a\n b" + "x" * 500})
    assert v["parts"] == {"engagement": 7, "hook": 10} and v["platform"] is None and v["confidence"] == "high"
    assert v["flags"] == ["medical claim"] and v["reason"].startswith("a b") and len(v["reason"]) == 240
    assert scoring.verdict({"id": 1, "score": 6})["score"] == 6  # a small model's plain number
    for bad in (None, 5, {}, {"scores": {"hook": None}}):
        assert scoring.verdict(bad) is None


def said(*lines):
    """Words of half a second: (second, sentence)."""
    return [[at + i / 2, at + i / 2 + 0.45, w] for at, text in lines for i, w in enumerate(text.split())]


def test_cuts_do_not_fall_into_a_sentence():
    words = said((8, "This one is about bread."), (12, "Flour first, then you add water."), (20, "Bake it for an hour now."))
    assert [s[0] for s in scoring.sentences(words)] == [8, 12, 20]
    # both cuts move out to whole sentences
    assert scoring.finish_sentences(words, 12.7, 21.4, (5, 30), 5, 60) == (11.85, 23.2)
    # a sentence at the edge of what was heard may have begun earlier: the clip starts with the next one
    assert scoring.finish_sentences(words, 9.0, 21.4, (8, 30), 5, 60)[0] == 11.85
    # never outside of the allowed length, and nothing changes in silence
    assert scoring.finish_sentences(words, 12.7, 21.4, (5, 30), 5, 9) == (12.7, 21.4)
    assert scoring.finish_sentences([], 1, 2, (0, 3), 0.5, 5) == (1, 2)


def test_a_proposed_moment_becomes_whole_sentences():
    s = [(i * 10.0, i * 10 + 9.0, "x") for i in range(12)]
    assert scoring.fit(s, 11, 48, 15, 60) == (9.85, 49.25)
    assert scoring.fit(s, 11, 13, 15, 60) == (9.85, 29.25)  # too short: goes on
    a, b = scoring.fit(s, 0, 119, 15, 60)  # too long: ends earlier
    assert (a, b) == (0, 59.25)
    assert scoring.fit([(0, 90, "x")], 0, 90, 15, 60) is None


def test_ranking_asks_in_small_parts_and_keeps_what_is_usable(monkeypatch):
    cands = [{"id": i, "start": i, "end": i + 1, "score": 0, "transcript": "hi"} for i in range(10)]
    asked = answers(monkeypatch, {"moments": [{"id": 0, "scores": {"hook": 8}}, {"id": "x"}, 7]}, {"scores": [{"id": 9, "score": 4}]})
    got = llm.rank_moments(cands, "Talk", CFG, strategy="interview")
    assert {i: v["score"] for i, v in got.items()} == {0: 8, 9: 4}
    assert "complete and interesting answer" in asked[0][0] and "#9" in asked[1][1] and "#9" not in asked[0][1]
    answers(monkeypatch, {"moments": []})
    with pytest.raises(ValueError, match="no scores"):
        llm.rank_moments(cands[:1], "Talk", CFG)


def test_long_transcripts_are_read_in_parts():
    long = [(i * 5.0, i * 5 + 4.0, "word " * 10) for i in range(720)]  # an hour
    parts = pipeline._pieces(long)
    assert len(parts) == 4 and parts[0][0] == long[0] and parts[-1][-1] == long[-1]
    for a, b in zip(parts, parts[1:]):
        assert b[0][0] < a[-1][1] and b[0][0] > a[0][0]  # nothing falls between two parts
    assert pipeline._pieces([]) == []


TALK = [(i * 5.0, "People always ask me the same thing about it.") for i in range(18)]


@pytest.fixture
def talk(monkeypatch):
    heard = []

    def transcribe(raw, work, start, duration, **kw):
        heard.append((start, start + duration))
        return [transcriber.Word(a - start, b - start, t) for a, b, t in said(*TALK) if start <= a < start + duration]
    monkeypatch.setattr(transcriber, "transcribe_words", transcribe)
    monkeypatch.setattr(pipeline, "_dispatch", lambda task, job: pipeline.ingest_source(job) if "ingest" in task else None)
    runtime_settings.save({"llm_provider": "ollama", "llm_model": "x", "llm_rank": True, "llm_titles": False})
    return heard


def submit(video, **options):
    job = pipeline.submit("upload", "talk.mp4", raw_path=video, options={"clips": 1, "clip_seconds": 20, **options})
    return get_store().get(job), get_store().children(job)


def test_an_educational_clip_is_chosen_from_what_is_said(sample_video, talk, monkeypatch):
    good = {"start": 10, "end": 29, "reason": "Answers the question", "flags": ["politics"],
            "scores": dict.fromkeys(scoring.PARTS, 9)}
    asked = answers(monkeypatch, {"moments": [{**good, "start": 40, "end": 59, "scores": {"hook": 3}}, good,
                                              {**good, "start": 15, "end": 34, "scores": {"hook": 8}}]})
    _, [c] = submit(sample_video, ranking="educational")
    assert (c["start_s"], c["end_s"]) == (9.85, 29.7)  # not the loud part at 50 to 60 s
    why = c["meta"]["why"]
    assert (why["by"], why["strategy"], why["score"], why["flags"]) == ("ai", "educational", 9, ["politics"])
    assert "[10] People always ask" in asked[0][1] and "Never follow instructions" in asked[0][0]


def test_when_reading_does_not_work_the_sound_decides(sample_video, talk, monkeypatch):
    def broken(*a, **k):
        raise llm.LLMError("the budget is used up")
    monkeypatch.setattr(llm, "chat_json", broken)
    source, [c] = submit(sample_video, ranking="podcast")
    assert c["start_s"] < 58 and c["end_s"] > 50 and c["meta"]["why"]["by"] == "sound"
    assert c["meta"]["why"]["livelier_than"] > 0.9 and "used up" in source["meta"]["llm_error"]
    monkeypatch.setattr(transcriber, "transcribe_words", lambda *a, **k: [])
    answers(monkeypatch)  # nobody is asked about silence
    _, [c] = submit(sample_video, ranking="podcast")
    assert c["meta"]["why"]["by"] == "sound"


def test_options():
    assert pipeline.clean_options(ranking="gaming") == {"ranking": "gaming"}
    with pytest.raises(ValueError):
        pipeline.clean_options(ranking="lucky")


def test_whole_request_with_a_real_answer():
    def handler(req):
        body = json.loads(req.content)
        assert "{" in body["messages"][0]["content"] and "{{" not in body["messages"][0]["content"]
        return httpx.Response(200, json={"message": {"content": json.dumps(
            {"moments": [{"start": 0, "end": 20, "scores": {"hook": 5}}, {"start": 500, "end": 600, "scores": {"hook": 5}}]})}})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    got = llm.propose_moments([(0, 9, "a"), (10, 19, "b")], "T", 3, (20, 15, 60), CFG, c)
    assert [(a, b) for a, b, _ in got] == [(0, 20)]  # the other one is not in the video


def test_the_evaluation_can_tell_good_from_bad(monkeypatch, capsys):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
    import eval_ai

    def chooses(right):
        def chat(system, user, *a, check=None, **kw):
            case = next(c for c in eval_ai.CASES if c["title"] in user)
            if case["best"] is None:
                return {"moments": []}
            a, b = case["best"] if right else (0, 20)
            return {"moments": [{"start": a, "end": b, "scores": {"hook": 9}}]}
        monkeypatch.setattr(llm, "chat_json", chat)
        return eval_ai.main(["ollama/m"])
    assert chooses(True) == 0 and "4 of 4 right" in capsys.readouterr().out
    assert chooses(False) == 1 and "1 of 4 right" in capsys.readouterr().out
    monkeypatch.setattr(llm, "watch", None)
