"""TikTok. The docs: developers.tiktok.com/docs/en/oauth-user-access-token-management"""
from __future__ import annotations

from urllib.parse import urlencode

from app.config import get_settings
from app.modules.social.platforms import base
from app.modules.social.platforms.base import Found, Health, NeedsReconnect, Refused, Tokens, Unavailable, address, ask, log, until

NAME, PLATFORMS = "TikTok", ("tiktok",)
SCOPES = "user.info.basic", "video.publish", "video.list"
API = "https://open.tiktokapis.com/v2"


def configured() -> bool:
    s = get_settings()
    return bool(s.tiktok_client_key and s.tiktok_client_secret)


def sign_in_url(state: str, challenge: str, redirect: str) -> str:
    return address("https://www.tiktok.com/v2/auth/authorize/") + "?" + urlencode({
        "client_key": get_settings().tiktok_client_key, "scope": ",".join(SCOPES), "response_type": "code",
        "redirect_uri": redirect, "state": state, "disable_auto_auth": "1"})


def _token(**form: str) -> dict:
    s = get_settings()
    status, d = ask("POST", f"{API}/oauth/token/", NAME, data={
        "client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret, **form})
    if status == 200 and d.get("access_token"):
        return d
    if d.get("error") in ("invalid_grant", "access_denied"):
        raise NeedsReconnect("TikTok does not accept the permission any more. It was withdrawn or it expired.")
    log.error("TikTok refused a token request: %s", d.get("error"))
    raise Unavailable("TikTok did not accept this request. Please try again later.")


def _tokens(d: dict) -> Tokens:
    return Tokens(d["access_token"], d["refresh_token"], until(d.get("expires_in")))


def check_answer(status: int, d: dict) -> None:
    error = d.get("error") if isinstance(d.get("error"), dict) else {}
    code = error.get("code")
    if status < 400 and code in (None, "ok"):
        return
    if code in ("access_token_invalid", "scope_not_authorized", "scope_permission_missed"):
        raise NeedsReconnect("TikTok does not accept the permission any more.")
    if code in ("rate_limit_exceeded", "internal_error", "reached_active_user_cap", "spam_risk_too_many_posts"):
        raise Unavailable("TikTok's limit is reached for now." if code != "internal_error" else "TikTok is not available right now.")
    if code == "unaudited_client_can_only_post_to_private_accounts":
        raise Refused("TikTok has not approved ClipForge for public posts yet. Until then it only posts to private accounts.")
    raise Refused(f"TikTok refused this: {str(error.get('message') or code or status)[:300]}")


def _me(tokens: Tokens) -> dict:
    status, d = ask("GET", f"{API}/user/info/", NAME, params={"fields": "open_id,display_name"},
                    headers={"Authorization": f"Bearer {tokens.access}"})
    check_answer(status, d)
    return (d.get("data") or {}).get("user") or {}


def finish(code: str, verifier: str, redirect: str) -> list[Found]:
    d = _token(grant_type="authorization_code", code=code, redirect_uri=redirect)
    if not set(SCOPES) <= set(d.get("scope", "").split(",")):
        raise Refused("TikTok was not given all permissions. Try again, and leave every permission switched on.")
    tokens = _tokens(d)
    return [Found("tiktok", d["open_id"], _me(tokens).get("display_name") or "TikTok", tokens, until(d.get("refresh_expires_in")))]


def refresh(tokens: Tokens) -> tuple[Tokens, str | None]:
    """The refresh token can change. Then only the new one works."""
    d = _token(grant_type="refresh_token", refresh_token=tokens.refresh)
    return _tokens({"refresh_token": tokens.refresh, **d}), until(d.get("refresh_expires_in"))


def revoke(tokens: Tokens) -> None:
    s = get_settings()
    base.withdraw(f"{API}/oauth/revoke/", NAME, client_key=s.tiktok_client_key, client_secret=s.tiktok_client_secret, token=tokens.access)


def check(platform: str, external_id: str, tokens: Tokens) -> Health:
    me = _me(tokens)
    if me.get("open_id") != external_id:
        raise NeedsReconnect("This login belongs to another TikTok account now.")
    return Health(me.get("display_name") or "TikTok")
