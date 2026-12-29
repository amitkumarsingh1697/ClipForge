"""What each platform takes. Checked when a post is planned, so that a problem shows then and not at posting time.

The numbers are the platforms' own, read in December 2026:
  YouTube    developers.google.com/youtube/v3/docs/videos
  Instagram  developers.facebook.com/docs/instagram-platform/content-publishing
  Facebook   developers.facebook.com/docs/video-api/guides/reels-publishing
  TikTok     developers.tiktok.com/docs/en/content-posting-api-reference-direct-post
"""
from __future__ import annotations

import re
from typing import Any

from app.modules.content.models import ClipVersion

YOUTUBE_VISIBILITY = "public", "unlisted", "private"
TIKTOK_VISIBILITY = "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"
SECONDS = {"youtube": (1, 43200), "instagram": (3, 900), "facebook": (3, 90), "tiktok": (3, 600)}


def texts(platform: str, copy: dict) -> dict[str, Any]:
    """What is written next to the video: exactly the approved words."""
    if platform == "youtube":
        return {"title": copy.get("title") or "", "text": copy.get("youtube_description") or "",
                "tags": copy.get("youtube_tags") or [], "category": str(copy.get("youtube_category") or "24")}
    return {"text": copy.get(platform) or ""}


def options(platform: str, wanted: dict) -> dict:
    """The settings this platform knows, or ValueError in words for people."""
    visibility = wanted.get("visibility")
    if platform == "youtube":
        if visibility not in YOUTUBE_VISIBILITY:
            raise ValueError("Choose who can see the video on YouTube.")
        return {"visibility": visibility, "made_for_kids": bool(wanted.get("made_for_kids"))}
    if platform == "tiktok":
        if visibility not in TIKTOK_VISIBILITY:
            raise ValueError("Choose who can see the video on TikTok.")
        if wanted.get("paid_partnership") and visibility == "SELF_ONLY":
            raise ValueError("TikTok does not allow a paid partnership in a private video.")
        return {"visibility": visibility} | {k: bool(wanted.get(k)) for k in
                                             ("comments", "duet", "stitch", "own_brand", "paid_partnership")}
    return {}


def problem(platform: str, v: ClipVersion) -> str | None:
    """Why this version can't be posted there, in words for people."""
    shortest, longest = SECONDS[platform]
    t = texts(platform, v.copy)
    if not shortest <= v.duration_s <= longest + 0.5:
        return f"The clip has {round(v.duration_s)} seconds. Allowed are {shortest} to {longest}."
    if platform == "youtube":
        if not t["title"].strip() or len(t["title"]) > 100 or re.search(r"[<>]", t["title"] + t["text"]):
            return "YouTube needs a title with at most 100 characters, and takes no < or > in the texts."
        if len(t["text"].encode()) > 5000:
            return "The description is too long for YouTube."
    if platform in ("instagram", "tiktok") and len(t["text"].encode("utf-16-le")) // 2 > 2200:
        return "The text has more than 2,200 characters."
    if platform == "instagram" and len(re.findall(r"#\w", t["text"])) > 30:
        return "Instagram takes at most 30 hashtags."
    if platform == "facebook" and (v.width * 16 != v.height * 9 or v.width < 540):
        return "Facebook Reels have to be vertical (9:16)."
    return None
