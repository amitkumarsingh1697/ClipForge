"""Asks the platforms how posts are doing. A number they don't give stays empty, and is never guessed or set to zero.

The docs: developers.google.com/youtube/v3/docs/videos/list, developers.google.com/youtube/analytics/channel_reports, developers.tiktok.com/doc/tiktok-api-v2-video-query and
developers.facebook.com/docs, "Instagram Media Insights" and "Video insights"
"""
from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import Any

from app.modules.posts.models import Post
from app.modules.social.platforms import google, meta, tiktok
from app.modules.social.platforms.base import NeedsReconnect, Refused, Tokens, ask

log = logging.getLogger(__name__)
COUNTS = "views", "likes", "comments", "shares", "saves"


@dataclass
class Numbers:
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    saves: int | None = None
    avg_watch_s: float | None = None
    avg_view_pct: float | None = None

    @property
    def empty(self) -> bool:
        return all(v is None for v in asdict(self).values())


Said = Numbers | str  # the numbers, or why there are none
GONE = "It is not on {} any more, or it can't be seen."


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _float(v: Any) -> float | None:
    return float(v) if isinstance(v, int | float) and math.isfinite(v) else None


def _youtube(posts: list[Post], tokens: Tokens) -> dict[Post, Said]:
    out: dict[Post, Said] = {}
    for some in batched(posts, 50):
        status, d = ask("GET", f"{google.API}/videos", "YouTube", headers={"Authorization": f"Bearer {tokens.access}"},
                        params={"part": "statistics", "id": ",".join(p.external_id for p in some), "maxResults": 50})
        google.check_answer(status, d)
        found = {v["id"]: v.get("statistics") or {} for v in d.get("items") or []}
        for p in some:
            n = found.get(p.external_id)
            out[p] = GONE.format("YouTube") if n is None else Numbers(
                _int(n.get("viewCount")), _int(n.get("likeCount")), _int(n.get("commentCount")))
        _youtube_watching({p.external_id: out[p] for p in some if isinstance(out[p], Numbers)}, min(p.published_at for p in some), tokens)
    return out


def _youtube_watching(found: dict[str, Numbers], since: datetime, tokens: Tokens) -> None:
    """Shares and watch time are in another interface, two or three days late. Accounts can be connected without it."""
    if not found:
        return
    status, d = ask("GET", f"{google.ANALYTICS}/reports", "YouTube", headers={"Authorization": f"Bearer {tokens.access}"}, params={
        "ids": "channel==MINE", "startDate": f"{since - timedelta(days=1):%Y-%m-%d}", "endDate": f"{datetime.now(UTC):%Y-%m-%d}",
        "metrics": "views,shares,averageViewDuration,averageViewPercentage", "dimensions": "video",
        "filters": f"video=={','.join(found)}", "sort": "-views", "maxResults": len(found)})
    if status >= 400:  # not allowed for this account, or not switched on in our Google project
        log.info("no watch time from YouTube: %s", status)
        return
    names = [c.get("name") for c in d.get("columnHeaders") or []]
    for row in d.get("rows") or []:
        got = dict(zip(names, row))
        if (n := found.get(got.get("video"))) and got.get("views"):  # without views, the averages mean nothing
            n.shares, n.avg_watch_s, n.avg_view_pct = _int(got.get("shares")), _float(got.get("averageViewDuration")), _float(got.get("averageViewPercentage"))


def _insights(path: str, metrics: str, tokens: Tokens) -> dict[str, Any]:
    d = meta.call("GET", path, tokens.access, params={"metric": metrics, "period": "lifetime"})
    return {m["name"]: m["values"][0].get("value") for m in d.get("data") or [] if m.get("values")}


def _each(read: Callable[[Post, Tokens], Said]) -> Callable[[list[Post], Tokens], dict[Post, Said]]:
    """One question for each post. A refusal is about that post only."""
    def ask_all(posts: list[Post], tokens: Tokens) -> dict[Post, Said]:
        out: dict[Post, Said] = {}
        for p in posts:
            try:
                out[p] = read(p, tokens)
            except Refused as e:
                out[p] = str(e)
        return out
    return ask_all


def _instagram(p: Post, tokens: Tokens) -> Said:
    n = _insights(f"{p.external_id}/insights", "views,likes,comments,shares,saved,ig_reels_avg_watch_time", tokens)
    watch = _int(n.get("ig_reels_avg_watch_time"))
    return Numbers(_int(n.get("views")), _int(n.get("likes")), _int(n.get("comments")), _int(n.get("shares")), _int(n.get("saved")),
                   None if watch is None else watch / 1000)


def _facebook(p: Post, tokens: Tokens) -> Said:
    n = _insights(f"{p.external_id}/video_insights", "fb_reels_total_plays,post_video_likes_by_reaction_type,"
                  "post_video_social_actions,post_video_avg_time_watched", tokens)
    reactions, actions = n.get("post_video_likes_by_reaction_type"), n.get("post_video_social_actions")
    # These two are lists of what happened. Something that is not on the list has not happened
    done = {k.upper(): v for k, v in actions.items()} if isinstance(actions, dict) else None
    watch = _int(n.get("post_video_avg_time_watched"))
    return Numbers(_int(n.get("fb_reels_total_plays")), sum(reactions.values()) if isinstance(reactions, dict) else None,
                   None if done is None else done.get("COMMENT", 0), None if done is None else done.get("SHARE", 0), None,
                   None if watch is None else watch / 1000)


def _tiktok_id(p: Post, tokens: Tokens) -> str | None:
    """TikTok tells the id of a public video only after its check, which can end after we posted it."""
    if not p.progress.get("publish_id"):
        return None
    status, d = ask("POST", f"{tiktok.API}/post/publish/status/fetch/", "TikTok", json={"publish_id": p.progress["publish_id"]},
                    headers={"Authorization": f"Bearer {tokens.access}"})
    try:
        tiktok.check_answer(status, d)
    except Refused:  # it forgets uploads after a while
        return None
    d = d.get("data") or {}
    ids = d.get("publicaly_available_post_id") or d.get("publicly_available_post_id") or []  # TikTok's own spelling
    return str(ids[0]) if ids else None


def _tiktok(posts: list[Post], tokens: Tokens) -> dict[Post, Said]:
    for p in posts:
        p.external_id = p.external_id or _tiktok_id(p, tokens)
    ids = {p: p.external_id for p in posts}
    out: dict[Post, Said] = {p: "TikTok gives numbers only for videos that everyone can see." for p, i in ids.items() if not i}
    for some in batched([p for p, i in ids.items() if i], 20):
        status, d = ask("POST", f"{tiktok.API}/video/query/", "TikTok", headers={"Authorization": f"Bearer {tokens.access}"},
                        params={"fields": "id,view_count,like_count,comment_count,share_count"},
                        json={"filters": {"video_ids": [ids[p] for p in some]}})
        tiktok.check_answer(status, d)
        found = {str(v["id"]): v for v in (d.get("data") or {}).get("videos") or []}
        for p in some:
            n = found.get(ids[p])
            out[p] = GONE.format("TikTok") if n is None else Numbers(
                *(_int(n.get(f"{k}_count")) for k in ("view", "like", "comment", "share")))
    return out


ASK = {"youtube": _youtube, "instagram": _each(_instagram), "facebook": _each(_facebook), "tiktok": _tiktok}
LABEL = {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook", "tiktok": "TikTok"}


def read(platform: str, posts: list[Post], tokens: Tokens) -> dict[Post, Said]:
    """All posts are of one account. Raises Unavailable, when asking later can help."""
    name = LABEL[platform]
    known = [p for p in posts if p.external_id or platform == "tiktok"]
    out: dict[Post, Said] = {p: f"{name} did not say which video this is." for p in posts if p not in known}
    try:
        out |= ASK[platform](known, tokens)
    except NeedsReconnect:  # posting may still be allowed, so the account is not marked as lost here
        out |= {p: f"{name} does not let ClipForge read this account's numbers. Connect it again and allow that." for p in known}
    except Refused as e:
        out |= {p: str(e) for p in known}
    return {p: f"{name} has no numbers for it yet. They can take two days." if isinstance(v, Numbers) and v.empty else v
            for p, v in out.items()}
