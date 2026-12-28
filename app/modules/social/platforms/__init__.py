"""One module per company that people sign in to. They all have the same functions."""
from app.modules.social.platforms import google, meta, tiktok

PROVIDERS = {"google": google, "meta": meta, "tiktok": tiktok}
LABELS = {"youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook", "tiktok": "TikTok"}


def of(platform: str):
    return next(m for m in PROVIDERS.values() if platform in m.PLATFORMS)
