"""Learning from views, hook-style A/B tests, reaction-aware audio, covers and live chat signals."""
import json
import random
import time
from pathlib import Path

import httpx
import numpy as np

from app import pipeline
from app.services import highlight_ai, learning, llm, moments, transcriber
from app.utils import runtime_settings
from app.utils.job_store import get_store


def _clips(n, views_fn, age_h=100.0, style_fn=None):
    rng = random.Random(1)
    now = time.time()
    out = []
    for i in range(n):
        audio, rank = rng.uniform(-1, 2), rng.uniform(0, 10)
        meta = {"audio_score": audio, "llm_rank_score": rank, "views_youtube": int(views_fn(audio, rank)),
                "published_at": now - age_h * 3600, "hook_style": style_fn(i) if style_fn else None}
        out.append({"id": f"c{i}", "meta": meta, "created_at": now - age_h * 3600})
    return out


def test_learning_shifts_weight_toward_what_got_views():
    # views follow the AI rank, not the audio score
    clips = _clips(40, lambda a, r: np.expm1(1 + 0.6 * r))
    d = learning.learn(clips)
    assert d["n"] == 40 and d["weights"]["llm"] > 0.6 > d["weights"]["audio"]
    good = learning.predict_percentile({"audio": 0.0, "llm_rank": 9.5})
    bad = learning.predict_percentile({"audio": 0.0, "llm_rank": 0.5})
    assert good > 80 > 20 > bad
    v_good = learning.calibrated_virality(50, {"audio": 0.0, "llm_rank": 9.5})
    v_bad = learning.calibrated_virality(50, {"audio": 0.0, "llm_rank": 0.5})
    assert v_good > 50 > v_bad
    assert "Learned from 40 clips" in learning.summary()


def test_learning_waits_for_enough_old_clips():
    d = learning.learn(_clips(30, lambda a, r: 100, age_h=5))  # too new: views still climbing
    assert d["n"] == 0 and d["weights"] == learning.DEFAULT_WEIGHTS and d["model"] is None
    assert learning.calibrated_virality(63, {"audio": 1.0}) == 63
    d = learning.learn(_clips(5, lambda a, r: 100))
    assert d["model"] is None and "5 of 8" in learning.summary(d)


def test_hook_styles_rotate_then_favour_the_winner():
    styles = list(learning.HOOK_STYLES)
    # no data yet: the least-used style among this video's clips
    assert learning.choose_hook_style(styles, data={}, used_count={"curiosity": 1}) == "question"
    assert learning.choose_hook_style(styles, data={}, used_count={"curiosity": 1, "question": 1}) == "bold_claim"
    clips = _clips(30, lambda a, r: 0, style_fn=lambda i: styles[i % 3])
    for c in clips:  # question hooks get 10x the views
        c["meta"]["views_youtube"] = 1000 if c["meta"]["hook_style"] == "question" else 100
    d = learning.learn(clips)
    assert d["hook_styles"]["question"]["avg_views"] == 1000
    picks = [learning.choose_hook_style(styles, data=d, rng=random.Random(i)) for i in range(200)]
    assert 0.6 < picks.count("question") / 200 < 0.8  # mostly the winner, ~30% keep testing the others
    assert learning.choose_hook_style(["curiosity"], data=d) == "curiosity"


def test_metadata_has_hook_styles_and_cover_line():
    reply = {"hook": "Wait for what he says", "title": "Kai Cenat Loses It", "cover_text": "HE LOST IT",
             "cover_word": "LOST", "hooks": {"curiosity": "Wait for what he says", "question": "Would you laugh?",
                                             "bold claim": "Funniest GTA moment ever"}}

    def handler(req):
        return httpx.Response(200, json={"message": {"content": json.dumps(reply)}})
    cfg = {**runtime_settings.DEFAULTS, "llm_provider": "ollama", "llm_model": "llama3.1:8b"}
    md = llm.clip_metadata("lol", "Kai Cenat GTA", "vertical", cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert md["hooks_by_style"] == {"curiosity": "Wait for what he says", "question": "Would you laugh?",
                                    "bold_claim": "Funniest GTA moment ever"}
    assert md["cover_text"] == "HE LOST IT" and md["cover_word"] == "LOST"
    assert "Would you laugh?" in md["hook_options"]
    reply.update(cover_word="banana")  # a word that is not in the cover line is dropped
    md = llm.clip_metadata("", "", "vertical", cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert md["cover_word"] is None


def test_reaction_curve_prefers_laughing_over_game_noise():
    sr, dur = 22050, 60
    rng = np.random.default_rng(0)
    y = 0.02 * rng.standard_normal(sr * dur)
    tt = np.arange(sr * 4) / sr
    noise = rng.standard_normal(tt.size)
    noise *= 0.3 / noise.std()
    harm = sum(np.sin(2 * np.pi * 260 * k * tt) / k for k in range(1, 6))
    laugh = harm * (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * 5 * tt)))  # "ha-ha-ha" at 5 per second
    laugh *= 0.3 / laugh.std()
    y[15 * sr:19 * sr] += noise  # explosion / static, same loudness
    y[35 * sr:39 * sr] += laugh
    r = highlight_ai.reaction_curve(y.astype(np.float32), sr, int(dur / highlight_ai.HOP_S))

    def mean(a):
        return float(r[int(a / 0.5):int((a + 4) / 0.5)].mean())
    assert mean(35) > 3 * mean(15) and mean(15) < mean(35)
    assert mean(5) < mean(35)


def test_highlights_carry_reaction_score(sample_video, tmp_path):
    hl = highlight_ai.find_highlights(sample_video, tmp_path, target_s=20, top_n=1)
    assert hl[0].reaction is not None and hl[0].reaction >= 0


def test_thumbnail_text_style(tmp_path):
    p = transcriber.write_ass([], tmp_path / "c.ass", 1080, 1920, style="none", hook="He did NOT expect this ending",
                              hook_look="thumb", hook_highlight="ending")
    line = p.read_text().splitlines()[-1]
    assert ",Thumb," in line and "HE DID NOT" in line and "&H0000E6FF&}ENDING{" in line


def test_cover_frame_scoring(sample_video):
    t, why = pipeline.video_editor.pick_cover_frame(sample_video, 10, 20, samples=4, crop=lambda t: (0.5, 1.0))
    assert 10 <= t <= 20 and why["sharp"] > 0 and why["face"] == 0.0  # no faces in the test video


def test_chat_weights_and_twitch_parsing():
    assert moments.message_weight(moments.PAID + "gg") == 3.0
    assert moments.message_weight("CLIP IT") == 3.0 and moments.message_weight("hello") == 1.0
    raw = "@badge-info=;bits=100;color=#FF0000 :nick!nick@nick.tmi.twitch.tv PRIVMSG #chan :Cheer100 insane"
    assert moments.TwitchChat.parse_privmsg(raw) == moments.PAID + "Cheer100 insane"
    assert moments.TwitchChat.parse_privmsg(":n!n@n.tmi.twitch.tv PRIVMSG #chan :hi :)") == "hi :)"
    assert moments.TwitchChat.parse_privmsg("@a=b :tmi.twitch.tv ROOMSTATE #chan") is None


def test_paid_and_clip_requests_trigger_spikes():
    det = moments.SpikeDetector(window_s=10, ratio=2.5, min_msgs=8, warmup_s=60, cooldown_s=45)
    msgs, spikes = [], []
    for sec in range(0, 240):
        n = 1 if sec % 2 == 0 else 0
        text = "hello"
        if 180 <= sec < 190:
            n, text = 1, "clip it"  # same message speed, but everyone asks for a clip
        msgs += [(1000.0 + sec, text) for _ in range(n)]
        if det.check(msgs, now=1000.0 + sec):
            spikes.append(sec)
    assert spikes and 180 <= spikes[0] <= 190


def test_chat_delay_is_measured():
    rng = np.random.default_rng(3)
    levels, msgs = [], []
    loud = rng.random(300)
    for k in range(300):
        levels.append((5000.0 + k, float(loud[k])))
        for _ in range(int(loud[k] * 6)):  # chat follows the loudness 7 s later
            msgs.append((5000.0 + k + 7 + rng.random() * 0.5, "lol"))
    assert moments.estimate_lag(msgs, levels) == 7.0
    early = [(tm - 10, x) for tm, x in msgs]  # our copy of the video runs behind the real stream
    assert moments.estimate_lag(early, levels) == -3.0
    assert moments.estimate_lag(msgs, levels[:50]) is None  # not enough data yet
    flat = [(5000.0 + k, 1.0) for k in range(300)]
    assert moments.estimate_lag(msgs, flat) is None  # nothing to line up with


def test_render_rotates_hook_styles_and_uses_cover_line(sample_video, monkeypatch):
    runtime_settings.save({"llm_provider": "ollama", "llm_model": "x", "llm_titles": True})
    monkeypatch.setattr(transcriber, "transcribe_words", lambda *a, **k: [])
    monkeypatch.setattr(llm, "clip_metadata", lambda t, src, fmt, cfg=None, avoid=None: {
        "title": f"Moment {random.random():.5f}", "hook": "Wait for it",
        "hooks_by_style": {"curiosity": "Wait for it", "question": "Would you survive?", "bold_claim": "Best moment ever"},
        "cover_text": "NO WAY", "cover_word": "WAY", "virality": 70})
    job = pipeline.submit("upload", "gameplay.mp4", raw_path=sample_video,
                          options={"clips": 2, "clip_seconds": 15, "formats": ["square"]})
    clips = get_store().children(job)
    assert len(clips) == 2 and all(c["status"] == "awaiting_approval" for c in clips)
    styles = {c["meta"]["hook_style"] for c in clips}
    assert len(styles) == 2  # two clips from one video test two different hook styles
    for c in clips:
        m = c["meta"]
        assert m["hook_text"] == {"curiosity": "Wait for it", "question": "Would you survive?",
                                  "bold_claim": "Best moment ever"}[m["hook_style"]]
        cover = {s["key"]: s for s in m["progress"]["stages"]}["cover"]
        assert "NO WAY" in cover["detail"] and Path(m["cover_path"]).exists()
        assert m["llm_virality"] == 70 and "reaction_score" in m


def test_parallel_renders_still_get_different_styles():
    styles = list(learning.HOOK_STYLES)
    picks = {learning.choose_hook_style(styles, data={}, used_count={}, offset=i) for i in range(3)}
    assert picks == set(styles)


def test_learning_ignores_too_few_views_and_noise():
    # Amit's first run: 27 clips, 11 views between them -> nothing to learn
    clips = _clips(27, lambda a, r: 0)
    for c in clips[:11]:
        c["meta"]["views_youtube"] = 1
    d = learning.learn(clips)
    assert d["waiting_for"] == "views" and d["weights"] == learning.DEFAULT_WEIGHTS and d["model"] is None
    assert "only 11 views" in learning.summary(d)
    assert learning.calibrated_virality(63, {"audio": 2.0}, d) == 63
    # plenty of views, but every clip got the same
    d = learning.learn(_clips(30, lambda a, r: 500))
    assert d["waiting_for"] == "spread" and d["weights"] == learning.DEFAULT_WEIGHTS
    # views that vary but have nothing to do with what picked the clips
    rng = random.Random(7)
    d = learning.learn(_clips(40, lambda a, r: rng.lognormvariate(5, 1.2)))
    assert d["waiting_for"] == "signal" and d["weights"] == learning.DEFAULT_WEIGHTS, d.get("r2")


def test_hook_styles_not_trusted_without_real_views():
    styles = list(learning.HOOK_STYLES)
    clips = _clips(30, lambda a, r: 0, style_fn=lambda i: styles[i % 3])
    for c in clips:
        c["meta"]["views_youtube"] = 2 if c["meta"]["hook_style"] == "question" else 0
    d = learning.learn(clips)
    assert not d["hook_styles_trusted"]
    # still rotating, not locked onto "question"
    assert learning.choose_hook_style(styles, data=d, used_count={}, offset=0) == "curiosity"
