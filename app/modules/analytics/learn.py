"""What works for a client: which kinds of their own clips reach more people than their others, on one platform.

Only what is unlikely to be chance is said, and only with enough clips. How it is found:
  * A clip counts with its views when it had been out for about a week, so that old and new ones can be compared.
  * Views are compared as ratios (logarithms), within one account, and without the account's own growth or decline.
  * For each kind of clip, 10,000 random divisions of the same clips show how often chance alone makes such a difference.
    Because many kinds are tried, the demands go up with their number (Holm's method).
It still shows what goes together, not what causes what. No AI is involved, and nothing crosses from one client to another.
"""
from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.analytics.models import LearnedModel, PostNumbers
from app.modules.analytics.service import hook_of, length_of
from app.modules.clients import service as clients
from app.modules.clients.models import Client
from app.modules.posts.models import Post
from app.modules.reports.models import Snapshot
from app.modules.reports.numbers import LABEL
from app.modules.social.models import SocialAccount
from app.modules.workspaces.models import Organization
from app.services.learning import HOOK_STYLES

log = logging.getLogger(__name__)
MIN_CLIPS, MIN_SIDE, MIN_VIEWS = 20, 8, 200  # clips on a platform, clips of a kind and of the others, views of all together
MOST_CLIPS, PERIOD = 400, timedelta(days=365)
AGE, YOUNGEST, OLDEST = timedelta(days=7), timedelta(days=5), timedelta(days=10)
SHUFFLES = 10_000
SURE, VERY_SURE = 0.05, 0.01  # how often chance may do this
WORTH = 1.2  # a smaller difference is not worth changing anything for
AGAIN = timedelta(days=1)


@dataclass
class Clip:
    account: uuid.UUID
    at: datetime    # on the client's clock
    views: int
    traits: dict


@dataclass
class Finding:
    factor: str
    value: str
    more: bool       # these clips get more views than the others
    clips: int
    others: int
    ratio: float     # 1.5: typically half as many views again
    low: float       # with 95% certainty, the ratio is between these
    high: float
    chance: float    # how often chance alone makes such a difference, for as many kinds as were tried
    confidence: str  # high, medium


def _part_of_day(at: datetime) -> str:
    return "night" if at.hour < 5 or at.hour >= 22 else "morning" if at.hour < 12 else "afternoon" if at.hour < 17 else "evening"


FACTORS = {
    "hook": lambda c: hook_of(c.traits), "length": lambda c: length_of(c.traits), "captions": lambda c: c.traits.get("captions"),
    "goal": lambda c: c.traits.get("goal"), "format": lambda c: c.traits.get("format"), "time": lambda c: _part_of_day(c.at),
    "day": lambda c: "weekend" if c.at.weekday() >= 5 else "weekday"}


def _level(clips: list[Clip]) -> np.ndarray:
    """Each clip's views as a logarithm, next to what was usual for its account at that time."""
    y = np.log1p([c.views for c in clips])
    t = np.array([c.at.timestamp() for c in clips]) / 86_400
    for account in {c.account for c in clips}:
        i = np.array([c.account == account for c in clips])
        ti = t[i] - t[i].mean()
        slope = (ti @ y[i]) / (ti @ ti) if i.sum() >= MIN_CLIPS and ti.any() else 0.0
        y[i] -= y[i].mean() + slope * ti
    return y


def find(clips: list[Clip]) -> list[Finding]:
    """The differences that are most likely real, the surest first."""
    if len(clips) < MIN_CLIPS or sum(c.views for c in clips) < MIN_VIEWS:
        return []
    y, n = _level(clips), len(clips)
    tries: list[tuple[str, str, np.ndarray]] = []
    for factor, of in FACTORS.items():
        values = np.array([of(c) or "" for c in clips])
        # A clip that says nothing about this factor is on neither side
        kinds = [v for v in np.unique(values) if v]
        sided = [(v, values == v, (values != v) & (values != "")) for v in kinds]
        fit = [(v, a, b) for v, a, b in sided if a.sum() >= MIN_SIDE and b.sum() >= MIN_SIDE]
        for v, a, b in fit[:1] if len(kinds) == 2 else fit:  # of two kinds, one comparison says it all
            tries.append((factor, v, np.where(a, 1, np.where(b, -1, 0))))
    if not tries or y.std() < 1e-9:
        return []
    rng = np.random.default_rng(0)  # the same clips give the same answer
    sums = np.cumsum(rng.permuted(np.tile(y.astype(np.float32), (SHUFFLES, 1)), axis=1), axis=1)
    found = []
    for factor, value, side in tries:
        a, b = y[side == 1], y[side == -1]
        gap = a.mean() - b.mean()
        by_chance = sums[:, len(a) - 1] / len(a) - (sums[:, len(a) + len(b) - 1] - sums[:, len(a) - 1]) / len(b)
        p = (1 + np.count_nonzero(np.abs(by_chance) >= abs(gap) - 1e-6)) / (SHUFFLES + 1)
        found.append((p, factor, value, gap, a, b))
    found.sort(key=lambda f: (f[0], f[3] < 0, -abs(f[3])))  # what to do more of, before what to do less of
    out, strictest = [], 0.0
    for i, (p, factor, value, gap, a, b) in enumerate(found):
        strictest = max(strictest, min(1.0, p * (len(found) - i)))
        ratio = float(np.exp(abs(gap)))
        if strictest >= SURE or ratio < WORTH:
            continue
        if gap < 0 and len({FACTORS[factor](c) for c in clips} - {None, ""}) == 2:  # say it as advice to do more of the other
            value = next(v for c in clips if (v := FACTORS[factor](c)) and v != value)
            gap, a, b = -gap, b, a
        off = 1.96 * float(np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)))
        out.append(Finding(factor, str(value), bool(gap > 0), len(a), len(b), float(np.exp(gap)), float(np.exp(gap - off)),
                           float(np.exp(gap + off)), float(strictest), "high" if strictest < VERY_SURE else "medium"))
    log.debug("%s clips, %s comparisons, %s findings", n, len(tries), len(out))
    return out


def _clips(s: TenantSession, client_id: uuid.UUID, platform: str, zone: ZoneInfo) -> list[Clip]:
    age = Snapshot.captured_at - Post.published_at
    rows = s.execute(
        select(Post, Snapshot.views).distinct(Post.id).join(Snapshot, Snapshot.post_id == Post.id)
        .join(SocialAccount, SocialAccount.id == Post.social_account_id)
        .where(Post.client_id == client_id, Post.status == "published", SocialAccount.platform == platform, Snapshot.views.is_not(None),
               Post.published_at >= func.now() - PERIOD, age >= YOUNGEST, age <= OLDEST)
        .order_by(Post.id, func.abs(func.extract("epoch", age - AGE)))).all()
    # The same clip on two accounts of the platform is one clip: what it was like was decided once
    per_clip: dict[uuid.UUID, list[Clip]] = defaultdict(list)
    for post, views in rows:
        per_clip[post.clip_id or post.id].append(Clip(post.social_account_id, post.published_at.astimezone(zone), views, post.traits))
    newest = sorted((max(some, key=lambda c: c.views) for some in per_clip.values()), key=lambda c: c.at, reverse=True)[:MOST_CLIPS]
    known = defaultdict(int)
    for c in newest:
        known[c.account] += 1
    return [c for c in newest if known[c.account] >= 3]  # nothing is known yet about what is usual there


def _learn(s: TenantSession, client_id: uuid.UUID) -> dict:
    zone = ZoneInfo(s.scalar(select(func.coalesce(Client.timezone, Organization.timezone)).join(Organization, Organization.id == Client.org_id)
                             .where(Client.id == client_id)))
    there = set(s.scalars(select(SocialAccount.platform).join(PostNumbers, PostNumbers.social_account_id == SocialAccount.id)
                          .where(PostNumbers.client_id == client_id)))
    out = []
    for platform in (p for p in LABEL if p in there):
        if platform == "youtube" and not get_settings().youtube_insights:
            out.append({"platform": platform, "status": "not_allowed", "clips": 0, "findings": []})
            continue
        clips = _clips(s, client_id, platform, zone)
        status = "few_clips" if len(clips) < MIN_CLIPS else "few_views" if sum(c.views for c in clips) < MIN_VIEWS else "ready"
        out.append({"platform": platform, "status": status, "clips": len(clips), "findings": [asdict(f) for f in find(clips)]})
    return {"platforms": out}


def learn_due() -> int:
    """One round of the courier. Each client once a day."""
    done = 0
    for org_id in workspaces_from("system_orgs_with_clients_to_learn"):
        with tenant_session(org_id) as s:
            trained = LearnedModel.client_id == PostNumbers.client_id
            due = list(s.scalars(select(PostNumbers.client_id).distinct().outerjoin(LearnedModel, trained).where(
                PostNumbers.captured_at.is_not(None),
                LearnedModel.trained_at.is_(None) | (LearnedModel.trained_at <= func.now() - AGAIN))))
        for client_id in due:
            try:
                with tenant_session(org_id) as s:
                    model = _learn(s, client_id)
                    new = {"model": model, "sample_size": sum(p["clips"] for p in model["platforms"]), "trained_at": datetime.now(UTC)}
                    s.execute(insert(LearnedModel).values(org_id=org_id, client_id=client_id, **new)
                              .on_conflict_do_update(index_elements=["org_id", "client_id"], set_=new))
                done += 1
            except Exception:  # a mistake of ours must not stop the others
                log.exception("learning for client %s", client_id)
    return done


def _staff_only(ctx: Context) -> None:
    if ctx.is_external:  # advice for the people who make the clips
        raise ApiError(403, "forbidden", "Your role doesn't allow this.")


def insights(ctx: Context, client_id: uuid.UUID) -> tuple[dict, datetime | None]:
    _staff_only(ctx)
    with ctx.session() as s:
        clients.load(s, ctx, client_id)
        row = s.get(LearnedModel, (ctx.org_id, client_id))
        return (row.model, row.trained_at) if row else (_learn(s, client_id), None)


def newest(ctx: Context, limit: int) -> list[dict]:
    """The surest finding of each client, for the first page."""
    _staff_only(ctx)
    with ctx.session() as s:
        rows = s.execute(select(Client.id, Client.name, LearnedModel.model).join(LearnedModel, LearnedModel.client_id == Client.id)
                         .where(Client.id.in_(clients.visible_ids(ctx)), Client.status != "archived").order_by(func.lower(Client.name))).all()
    out = []
    for client_id, name, model in rows:
        found = [(f["chance"], -f["clips"], p["platform"], f) for p in model["platforms"] for f in p["findings"]]
        if found:
            _, _, platform, best = min(found, key=lambda x: x[:3])
            out.append({"client_id": client_id, "client": name, "platform": platform, "finding": best})
    return out[:limit]


def hook_style(model: dict | None) -> str | None:
    """The kind of hook that is proven to do better for this client, on the platform with the most clips to show for it."""
    best = [(p["clips"], f["value"]) for p in (model or {}).get("platforms", []) for f in p["findings"]
            if f["factor"] == "hook" and f["more"] and f["value"] in HOOK_STYLES]
    return max(best)[1] if best else None


def for_engine(org_id: uuid.UUID, client_id: uuid.UUID) -> dict | None:
    """What the engine's own learning (app/services/learning.py) would have written, if it knew this client. It uses the
    better hook for most new clips, and goes on trying the others."""
    with tenant_session(org_id) as s:
        row = s.get(LearnedModel, (org_id, client_id))
        better = hook_style(row and row.model)
    return better and {"n": row.sample_size, "hook_styles_trusted": True, "hook_styles": {
        k: {"n": MIN_SIDE, "mean_log_views": float(k == better)} for k in HOOK_STYLES}}
