"""N-3 and N-4: a client's own clips teach what works for them, and chance is not taken for a rule."""
import json
import random
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pg import database, db  # noqa: F401
from test_review import crew, more_clips, stage  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, mails, outbox, s3_server, sql, storage  # noqa: F401

from app.config import get_settings
from app.core.tenancy import tenant_session
from app.modules.all_models import Post, PostNumbers, SocialAccount
from app.modules.analytics import learn
from app.modules.reports.models import Snapshot
from app.services import learning

NOW = datetime.now(UTC).replace(hour=12)


def made(n, boost=0.0, seed=1, growth=0.0, spread=0.5, base=6.0):
    """n clips. Those that ask a question get e^boost times the views."""
    r, account, out = random.Random(seed), uuid.uuid4(), []
    for i in range(n):
        hook = r.choice(learning.HOOK_STYLES)
        y = base + r.gauss(0, spread) + growth * i / n + (boost if hook == "question" else 0)
        out.append(learn.Clip(account, NOW - timedelta(days=(n - i) * 2, hours=r.randrange(24)), int(2.718 ** y), {
            "hook": True, "hook_style": hook, "seconds": r.choice([15, 25, 45]), "captions": r.choice(["pop", "box"]), "goal": "gaming"}))
    return out


def test_a_real_difference_is_found_with_its_size():
    found = learn.find(made(90, boost=0.9))
    assert (found[0].factor, found[0].value, found[0].more) == ("hook", "question", True)
    assert found[0].low < 2.46 < found[0].high and found[0].confidence == "high" and found[0].clips + found[0].others == 90


def test_chance_is_seldom_taken_for_a_rule():
    wrong = sum(bool(learn.find(made(40, seed=i))) for i in range(100))
    assert wrong <= 10  # it may be wrong in about 5 of 100 cases, although each has a dozen comparisons


def test_growth_of_the_account_is_not_credited_to_what_changed_with_it():
    clips = made(80, growth=3.0, spread=0.3)
    for i, c in enumerate(clips):
        c.traits["captions"] = "pop" if i < 40 else "box"  # they switched half-way, while the account was growing
    assert not [f for f in learn.find(clips) if f.factor == "captions"]


def test_too_few_clips_or_views_say_nothing():
    assert learn.find(made(learn.MIN_CLIPS - 1, boost=3)) == []
    assert learn.find(made(40, boost=1, base=0.1, spread=0.1)) == []
    few = made(40)
    for i, c in enumerate(few):
        c.traits["hook_style"] = "question" if i < learn.MIN_SIDE - 1 else "curiosity"
        c.views = 90_000 if i < learn.MIN_SIDE - 1 else 100
    assert not [f for f in learn.find(few) if f.factor == "hook"]


def test_of_two_kinds_only_the_better_one_is_named():
    clips = made(60)
    for c in clips:
        c.views *= 4 if c.traits["captions"] == "pop" else 1
    assert [(f.value, f.more) for f in learn.find(clips) if f.factor == "captions"] == [("pop", True)]


@pytest.fixture
def posted(crew):  # noqa: F811
    """Puts such clips on a platform of a client, with their numbers of day 1 and day 7."""
    def put(boss, client_id, clips, platform="instagram"):
        with tenant_session(boss.org_uuid) as s:
            a = SocialAccount(id=uuid.uuid4(), client_id=uuid.UUID(client_id), platform=platform, external_id=str(uuid.uuid4()),
                              display_name="x", status="needs_reconnect")
            s.add(a)
            s.flush()
            for c in clips:
                p = Post(id=uuid.uuid4(), client_id=a.client_id, social_account_id=a.id, title="x", publish_at=c.at, published_at=c.at,
                         status="published", external_id=str(uuid.uuid4()), traits=c.traits)
                s.add(p)
                s.flush()
                s.add_all([PostNumbers(post_id=p.id, client_id=a.client_id, social_account_id=a.id, captured_at=NOW, views=10 ** 6),
                           Snapshot(post_id=p.id, captured_at=c.at + timedelta(days=1), views=1),
                           Snapshot(post_id=p.id, captured_at=c.at + timedelta(days=7), views=c.views)])
    return crew[0], put


def test_each_client_learns_only_from_their_own_posts(posted, agency, hire, db):  # noqa: F811
    boss, put = posted
    other = client(boss, "Other")
    put(boss, boss.client, made(60, boost=1.2))
    put(boss, other, made(12))
    assert learn.learn_due() == 2 and learn.learn_due() == 0  # once a day
    mine, theirs = (boss.get(f"/analytics/clients/{c}/insights") for c in (boss.client, other))
    assert mine["learned_at"] and mine["platforms"][0]["findings"][0]["value"] == "question" and mine["hook_used"] == "question"
    assert theirs["platforms"] == [{"platform": "instagram", "status": "few_clips", "clips": 12, "findings": []}]
    assert theirs["clips_needed"] == 20 and theirs["hook_used"] is None
    top = boss.get("/analytics/insights")["items"]
    assert [x["client_id"] for x in top] == [boss.client] and top[0]["finding"]["factor"] == "hook"
    # Another agency, a colleague of another client, and the client's own people
    nosy = agency("rival")
    assert nosy.get("/analytics/insights")["items"] == []
    assert code(nosy("GET", f"/analytics/clients/{boss.client}/insights")) == (404, "not_found")
    assert hire(boss, "mona", "account_manager", [other]).get("/analytics/insights")["items"] == []
    assert code(hire(boss, "vera", "viewer", [boss.client])("GET", f"/analytics/clients/{boss.client}/insights")) == (403, "forbidden")
    sql(db, "UPDATE learned_models SET trained_at = now() - interval '25 hours'")
    assert learn.learn_due() == 2


def test_youtube_is_left_out_until_it_is_allowed(posted, monkeypatch):
    boss, put = posted
    put(boss, boss.client, made(60, boost=1.2), "youtube")
    p = boss.get(f"/analytics/clients/{boss.client}/insights")["platforms"]
    assert p == [{"platform": "youtube", "status": "not_allowed", "clips": 0, "findings": []}]
    monkeypatch.setattr(get_settings(), "youtube_insights", True)
    assert boss.get(f"/analytics/clients/{boss.client}/insights")["platforms"][0]["findings"]


def test_the_engine_uses_the_better_hook_and_goes_on_trying(posted, tmp_path):
    boss, put = posted
    assert learn.for_engine(boss.org_uuid, uuid.UUID(boss.client)) is None
    put(boss, boss.client, made(60, boost=1.2))
    learn.learn_due()
    data = json.loads(json.dumps(learn.for_engine(boss.org_uuid, uuid.UUID(boss.client))))
    chosen = [learning.choose_hook_style(list(learning.HOOK_STYLES), data, random.Random(i)) for i in range(300)]
    assert 0.6 < chosen.count("question") / 300 < 0.8
    assert learning.calibrated_virality(50, {}, data) == 50 and learning.weights(data) == learning.DEFAULT_WEIGHTS
