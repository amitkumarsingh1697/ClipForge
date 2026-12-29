"""Facebook Pages, and the Instagram accounts that are linked to them.
The docs: developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login

A Page's token made from a long-lived login has no end date, but Meta ends the access to data after about 90 days
without a new login. That date is asked from Meta and shown to people in time.
"""
from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlencode

from app.config import get_settings
from app.modules.social.platforms.base import Found, Health, NeedsReconnect, Refused, Tokens, Unavailable, address, ask, log

NAME, PLATFORMS = "Meta", ("instagram", "facebook")
NEEDED = {"pages_show_list", "pages_read_engagement", "pages_manage_posts", "instagram_basic", "instagram_content_publish"}
WANTED = {"business_management", "read_insights", "instagram_manage_insights"}  # Pages of a business, and numbers


def configured() -> bool:
    s = get_settings()
    return bool(s.meta_app_id and s.meta_app_secret)


def graph(path: str) -> str:
    return f"https://graph.facebook.com/{get_settings().graph_api_version}/{path}"


def sign_in_url(state: str, challenge: str, redirect: str) -> str:
    s = get_settings()
    what = {"config_id": s.meta_login_config_id} if s.meta_login_config_id else {"scope": ",".join(sorted(NEEDED | WANTED))}
    return address(f"https://www.facebook.com/{s.graph_api_version}/dialog/oauth") + "?" + urlencode({
        "client_id": s.meta_app_id, "redirect_uri": redirect, "response_type": "code", "state": state,
        "auth_type": "rerequest", **what})


def call(method: str, path: str, token: str, **kw) -> dict:
    """For requests that may be repeated. The token travels in a header, so it is in no log of addresses."""
    status, d = ask(method, graph(path), NAME, headers={"Authorization": f"Bearer {token}"}, **kw)
    check_answer(status, d)
    return d


def check_answer(status: int, d: dict) -> None:
    error = d.get("error")
    if status < 400 and not error:
        return
    error = error if isinstance(error, dict) else {}
    code, message = error.get("code"), str(error.get("error_user_msg") or error.get("message") or status)[:300]
    if code in (102, 190) or code == 10 or isinstance(code, int) and 200 <= code < 300:
        raise NeedsReconnect("Meta does not accept the permission any more. It was withdrawn, or the password was changed.")
    if code in (1, 2, 4, 17, 32, 341, 613) or error.get("is_transient"):
        raise Unavailable("Meta is too busy, or its limit for ClipForge is used up for now.")
    raise Refused(f"Meta refused this: {message}")


def _exchange(**params: str) -> str:
    s = get_settings()
    status, d = ask("POST", graph("oauth/access_token"), NAME, data={
        "client_id": s.meta_app_id, "client_secret": s.meta_app_secret, **params})
    if status != 200 or not d.get("access_token"):
        log.error("Meta refused a token request: %s", (d.get("error") or {}).get("message"))
        raise Unavailable("Meta did not complete the sign-in. Please try again.")
    return d["access_token"]


def _until(token: str) -> datetime | None:
    """When a person has to sign in again, or NeedsReconnect if that is now."""
    s = get_settings()
    d = call("GET", "debug_token", f"{s.meta_app_id}|{s.meta_app_secret}", params={"input_token": token}).get("data") or {}
    if not d.get("is_valid"):
        raise NeedsReconnect("Meta does not accept the permission any more. It was withdrawn, or the password was changed.")
    ends = [datetime.fromtimestamp(d[k], UTC) for k in ("expires_at", "data_access_expires_at") if d.get(k)]
    return min(ends) if ends else None


def finish(code: str, verifier: str, redirect: str) -> list[Found]:
    short = _exchange(code=code, redirect_uri=redirect)
    login = _exchange(grant_type="fb_exchange_token", fb_exchange_token=short)  # the long-lived one
    given = {p["permission"] for p in call("GET", "me/permissions", login).get("data", []) if p.get("status") == "granted"}
    if not NEEDED <= given:
        raise Refused("Meta was not given all permissions. Try again, and leave every permission switched on.")
    pages, after = [], None
    for _ in range(10):
        d = call("GET", "me/accounts", login, params={
            "fields": "id,name,access_token,instagram_business_account{id,username}", "limit": 100,
            **({"after": after} if after else {})})
        pages += d.get("data", [])
        after = (d.get("paging") or {}).get("next") and d["paging"]["cursors"]["after"]
        if not after:
            break
    out, ends = [], _until(login)
    for p in pages:
        if not p.get("access_token"):
            continue
        page_ends = _until(p["access_token"]) or ends if len(pages) <= 20 else ends
        tokens, iso = Tokens(p["access_token"], page_id=p["id"]), page_ends.isoformat() if page_ends else None
        out.append(Found("facebook", p["id"], p["name"], tokens, iso))
        if ig := p.get("instagram_business_account"):
            out.append(Found("instagram", ig["id"], f"@{ig.get('username') or ig['id']}", tokens, iso))
    return out


def refresh(tokens: Tokens) -> tuple[Tokens, str | None]:
    raise NeedsReconnect("Please connect this account again.")  # Page tokens can't be refreshed


def revoke(tokens: Tokens) -> None:
    """Not possible with what we keep: a Page's own token can't end what the person agreed to. Deleting it is all we can
    do, and the person can remove ClipForge in Facebook's settings. The privacy page says so."""


def check(platform: str, external_id: str, tokens: Tokens) -> Health:
    ends = _until(tokens.access)
    if platform == "facebook":
        return Health(call("GET", external_id, tokens.access, params={"fields": "id,name"})["name"], ends)
    return Health("@" + call("GET", external_id, tokens.access, params={"fields": "id,username"})["username"], ends)
