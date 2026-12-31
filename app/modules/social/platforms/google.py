"""YouTube. The docs: developers.google.com/youtube/v3/guides/auth/server-side-web-apps"""
from __future__ import annotations

from urllib.parse import urlencode

from app.config import get_settings
from app.modules.social.platforms import base
from app.modules.social.platforms.base import Found, Health, NeedsReconnect, Refused, Tokens, Unavailable, address, ask, log, until

NAME, PLATFORMS = "YouTube", ("youtube",)
UPLOAD, READ = "https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"
STATISTICS = "https://www.googleapis.com/auth/yt-analytics.readonly"  # shares and watch time. Posting works without it
CHANGE = "https://www.googleapis.com/auth/youtube.force-ssl"  # to make a video public later. Posting works without it
API, ANALYTICS = "https://www.googleapis.com/youtube/v3", "https://youtubeanalytics.googleapis.com/v2"


def configured() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret)


def sign_in_url(state: str, challenge: str, redirect: str) -> str:
    # "consent" makes Google send a refresh token each time; "select_account" lets people switch to the client's login
    return address("https://accounts.google.com/o/oauth2/v2/auth") + "?" + urlencode({
        "client_id": get_settings().google_client_id, "redirect_uri": redirect, "response_type": "code",
        "scope": f"{UPLOAD} {READ} {STATISTICS} {CHANGE}", "access_type": "offline", "prompt": "consent select_account", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def token(**form: str) -> dict:
    s = get_settings()
    status, d = ask("POST", "https://oauth2.googleapis.com/token", "Google", data={
        "client_id": s.google_client_id, "client_secret": s.google_client_secret, **form})
    if status == 200:
        return d
    if d.get("error") == "invalid_grant":
        raise NeedsReconnect("Google does not accept the permission any more. It was withdrawn or it expired.")
    log.error("Google refused a token request: %s", d.get("error"))  # our own setup, not the customer's
    raise Unavailable("Google did not accept this server's settings.")


def finish(code: str, verifier: str, redirect: str) -> list[Found]:
    d = token(grant_type="authorization_code", code=code, code_verifier=verifier, redirect_uri=redirect)
    if not {UPLOAD, READ} <= set(d.get("scope", "").split()) or not d.get("refresh_token"):
        raise Refused("Google was not given all permissions. Try again, and tick every box that Google shows.")
    tokens = Tokens(d["access_token"], d["refresh_token"], until(d.get("expires_in")))
    expires = until(d.get("refresh_token_expires_in"))
    return [Found("youtube", c["id"], c["snippet"]["title"], tokens, expires) for c in _channels(tokens)]


def _channels(tokens: Tokens) -> list[dict]:
    status, d = ask("GET", f"{API}/channels", NAME, params={"part": "snippet", "mine": "true"},
                    headers={"Authorization": f"Bearer {tokens.access}"})
    check_answer(status, d)
    return d.get("items") or []


def check_answer(status: int, d: dict) -> None:
    if status < 400:
        return
    error = d.get("error") if isinstance(d.get("error"), dict) else {}
    reasons = {e.get("reason") for e in error.get("errors") or []}
    if status == 401 or reasons & {"insufficientPermissions", "youtubeSignupRequired", "authorizationRequired"}:
        raise NeedsReconnect("YouTube does not accept the permission any more.")
    if reasons & {"quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded"}:
        raise Unavailable("YouTube's limit for ClipForge is used up for now. It starts again at midnight Pacific time.")
    if "uploadLimitExceeded" in reasons:
        raise Unavailable("This channel has reached its upload limit. YouTube allows more after some hours.")
    raise Refused(f"YouTube refused this: {str(error.get('message') or status)[:300]}")


def refresh(tokens: Tokens) -> tuple[Tokens, str | None]:
    d = token(grant_type="refresh_token", refresh_token=tokens.refresh)
    return (Tokens(d["access_token"], d.get("refresh_token") or tokens.refresh, until(d.get("expires_in"))),
            until(d.get("refresh_token_expires_in")))


def revoke(tokens: Tokens) -> None:
    """Ends everything that this Google login allowed ClipForge."""
    base.withdraw("https://oauth2.googleapis.com/revoke", "Google", token=tokens.refresh or tokens.access)


def check(platform: str, external_id: str, tokens: Tokens) -> Health:
    found = next((c for c in _channels(tokens) if c["id"] == external_id), None)
    if found is None:
        raise NeedsReconnect("This login doesn't have the channel any more.")
    return Health(found["snippet"]["title"])


# What YouTube sets back to its default when a change leaves it out: developers.google.com/youtube/v3/docs/videos/update
KEPT = "embeddable", "license", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia"


def make_public(tokens: Tokens, video_id: str) -> str:
    """Returns who can see the video afterwards, as YouTube says."""
    headers = {"Authorization": f"Bearer {tokens.access}"}

    def look() -> dict:
        status, d = ask("GET", f"{API}/videos", NAME, params={"part": "status", "id": video_id}, headers=headers)
        check_answer(status, d)
        if not d.get("items"):
            raise Refused("YouTube does not have this video any more.")
        return d["items"][0]["status"]
    now = look()
    if now.get("privacyStatus") == "public":
        return "public"
    status, d = ask("PUT", f"{API}/videos", NAME, params={"part": "status"}, headers=headers, json={
        "id": video_id, "status": {k: now[k] for k in KEPT if k in now} | {"privacyStatus": "public"}})
    reasons = {e.get("reason") for e in (d.get("error") or {}).get("errors") or []} if status >= 400 else set()
    if "insufficientPermissions" in reasons:  # the account still posts, so it is not lost
        raise Refused("This account was connected without the permission to change videos. Connect it again, and tick every box that Google shows.")
    if "forbiddenPrivacySetting" in reasons:
        raise Refused("YouTube does not allow this video to be public. YouTube Studio says why.")
    check_answer(status, d)
    return look().get("privacyStatus") or "public"
