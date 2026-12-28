"""Google Drive, with the narrowest permission there is: `drive.file` opens only the files that a person picks in
Google's own window. ClipForge can't list, search or change anything else.

The docs: developers.google.com/workspace/drive/picker/guides/web-picker and .../drive/api/guides/manage-downloads
"""
from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from app.config import get_settings
from app.modules.social.platforms import google
from app.modules.social.platforms.base import NeedsReconnect, Refused, Tokens, Unavailable, address, ask, client, until

NAME = "Google Drive"
SCOPE = "https://www.googleapis.com/auth/drive.file"
API = "https://www.googleapis.com/drive/v3"
FIELDS = "id,name,size,mimeType,md5Checksum,capabilities(canDownload)"
PICKER = "https://apis.google.com/js/api.js"
CHUNK, TRIES = 1024 * 1024, 5


def configured() -> bool:
    return google.configured() and bool(get_settings().google_picker_key)


def app_id() -> str:
    """The number of the Google Cloud project. Without it, picked files stay closed to us. Client ids begin with it."""
    return get_settings().google_client_id.split("-")[0]


def sign_in_url(state: str, challenge: str, redirect: str) -> str:
    return address("https://accounts.google.com/o/oauth2/v2/auth") + "?" + urlencode({
        "client_id": get_settings().google_client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
        "access_type": "offline", "prompt": "consent select_account", "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256"})


def finish(code: str, verifier: str, redirect: str) -> tuple[Tokens, str]:
    """(tokens, the address of the Google account)"""
    d = google.token(grant_type="authorization_code", code=code, code_verifier=verifier, redirect_uri=redirect)
    if SCOPE not in d.get("scope", "").split() or not d.get("refresh_token"):
        raise Refused("Google was not given the permission. Try again, and tick the box that Google shows.")
    tokens = Tokens(d["access_token"], d["refresh_token"], until(d.get("expires_in")))
    status, d = ask("GET", f"{API}/about", NAME, params={"fields": "user(emailAddress)"}, headers=_sign(tokens))
    _check(status, d)
    return tokens, d["user"]["emailAddress"]


def _sign(tokens: Tokens) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens.access}"}


def _check(status: int, d: dict) -> None:
    if status < 400:
        return
    error = d.get("error") if isinstance(d.get("error"), dict) else {}
    reasons = {e.get("reason") for e in error.get("errors") or []}
    if status == 401 or "insufficientPermissions" in reasons:
        raise NeedsReconnect("Google Drive does not accept the permission any more.")
    if status == 404:
        raise Refused("This file is not in Google Drive any more, or it was not picked with this Google account.")
    if reasons & {"rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded", "sharingRateLimitExceeded"}:
        raise Unavailable("Google Drive's limit for ClipForge is used up for now.")
    if "downloadQuotaExceeded" in reasons:
        raise Refused("This file was downloaded too often lately, so Google Drive has closed it for up to a day.")
    if "cannotDownloadAbusiveFile" in reasons:
        raise Refused("Google Drive thinks this file is harmful and does not hand it out.")
    raise Refused(f"Google Drive refused this: {str(error.get('message') or status)[:300]}")


def look(tokens: Tokens, file_id: str) -> dict:
    status, d = ask("GET", f"{API}/files/{quote(file_id, safe='')}", NAME, headers=_sign(tokens),
                    params={"fields": FIELDS, "supportsAllDrives": "true"})
    _check(status, d)
    return d


def download(tokens: Callable[[], Tokens], file_id: str, size: int, path: Path, tell: Callable[[int], None]) -> None:
    """Goes on where it was when the connection breaks. Refuses a file that is not the one that was picked."""
    d = look(tokens(), file_id)
    if int(d.get("size") or 0) != size:
        raise Refused("This file was changed in Google Drive after it was picked. Delete it here and pick it again.")
    done, failures, md5 = 0, 0, hashlib.md5(usedforsecurity=False)
    with path.open("wb") as f:
        while done < size:
            before = done
            try:
                with client(60) as c, c.stream(
                        "GET", address(f"{API}/files/{quote(file_id, safe='')}"),
                        params={"alt": "media", "supportsAllDrives": "true"},
                        headers={**_sign(tokens()), "Range": f"bytes={done}-", "Accept-Encoding": "identity"}) as r:
                    if r.status_code >= 500 or r.status_code == 429:
                        raise Unavailable("Google Drive is not available right now.")
                    if r.status_code >= 400:
                        r.read()
                        try:
                            body = r.json()
                        except ValueError:
                            body = {}
                        _check(r.status_code, body if isinstance(body, dict) else {})
                    if r.status_code != 206 and done:
                        raise Unavailable("Google Drive did not go on where it stopped.")
                    for piece in r.iter_bytes(CHUNK):
                        done += len(piece)
                        if done > size:
                            raise Refused("This file is larger than Google Drive said.")
                        f.write(piece)
                        md5.update(piece)
                        tell(done)
                if done == before:
                    raise Unavailable("Google Drive sent nothing.")
            except (httpx.HTTPError, Unavailable) as e:
                failures = 1 if done > before else failures + 1
                if failures >= TRIES:
                    raise Unavailable("Google Drive could not be reached.") from e
                time.sleep(2 ** failures)
    if d.get("md5Checksum") and d["md5Checksum"] != md5.hexdigest():
        raise Refused("This file did not arrive as it is in Google Drive. Please try again.")
