"""Settings the user changes from the web UI (stored in <data_dir>/settings.json).

.env holds secrets and deployment choices; this file holds preferences that are
safe to edit from the browser, such as which local LLM and Whisper model to use.
"""
from __future__ import annotations

import json
import threading
from typing import Any
from urllib.parse import urlsplit

from app.config import get_settings
from app.engine.context import current
from app.utils.private_files import tighten, write_private

DEFAULTS: dict[str, Any] = {
    "llm_provider": "none",                    # see app.services.llm.PROVIDERS
    "llm_base_url": "http://localhost:11434",  # Ollama default; LM Studio is http://localhost:1234/v1
    "llm_model": "",
    "llm_api_key": "",                         # legacy single key (used when the provider has none in llm_keys)
    "llm_keys": {},                            # provider -> API key (cloud providers)
    "llm_key_urls": {},                        # provider -> the address its key was saved for
    "llm_titles": True,                        # write title, caption and hashtags from the transcript
    "llm_rank": False,                         # let the LLM help pick which moments become clips (slower)
    "whisper_model": None,                     # None = WHISPER_MODEL from .env
    "watermark": "",                           # your handle drawn on every clip, e.g. @peakmoments
    "beat_volume": None,                       # 0-1, None = BEAT_VOLUME from .env
    "caption_look": {},                        # font, position, size, capitals, words, color: transcriber.look
    "default_hashtags": "",                    # added when the LLM gives none
}
# Hosted edition only, through the job's preferences: "brand", the look of a client's clips, and "brand_notes", which tell
# the AI how the client talks.
BRAND = {"highlight": "#FFE600", "keyword": "#3DFF7A", "hook_text": "#000000", "hook_background": "#FFFFFF", "logo": None}
WHISPER_MODELS = ["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"]
_lock = threading.Lock()


def _path():
    return get_settings().data_dir / "settings.json"


def load() -> dict[str, Any]:
    data = dict(DEFAULTS)
    if ctx := current():
        return {**data, "whisper_model": ctx.settings.whisper_model, **ctx.preferences}
    p = _path()
    if p.exists():
        tighten(p)  # it can hold API keys
        try:
            data.update({k: v for k, v in json.loads(p.read_text()).items() if k in DEFAULTS})
        except (ValueError, OSError):
            pass
    if not data["whisper_model"]:
        data["whisper_model"] = get_settings().whisper_model
    return data


def save(changes: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        data = load()
        from app.services.llm import PROVIDERS

        key = changes.pop("llm_api_key", None)
        _bind_keys(data)  # before the address can change
        for k, v in changes.items():
            if k not in DEFAULTS:
                raise ValueError(f"unknown setting {k!r}")
            data[k] = v
        if data["llm_provider"] not in PROVIDERS:
            raise ValueError(f"llm_provider must be one of {', '.join(PROVIDERS)}")
        if key is not None:
            provider = data["llm_provider"]
            data["llm_keys"].pop(provider, None)
            data["llm_key_urls"].pop(provider, None)
            if key:
                data["llm_keys"][provider] = key
                data["llm_key_urls"][provider] = _address(data, provider)
        if data["whisper_model"] not in WHISPER_MODELS:
            raise ValueError(f"whisper_model must be one of {', '.join(WHISPER_MODELS)}")
        _check_look(data["caption_look"])
        vol = data["beat_volume"]
        if vol is not None and not 0 <= float(vol) <= 1:
            raise ValueError("beat_volume must be between 0 and 1")
        write_private(_path(), json.dumps(data, indent=2))
        return data


def _check_look(look: dict) -> None:
    from app.services.transcriber import FONTS, POSITIONS, SIZES

    for key, known in (("font", FONTS), ("position", POSITIONS), ("size", SIZES)):
        if look.get(key) and look[key] not in known:
            raise ValueError(f"caption {key} must be one of {', '.join(known)}")


def brand(data: dict[str, Any]) -> dict[str, Any]:
    return {**BRAND, **(data.get("brand") or {})}


def caption_look(data: dict[str, Any]):
    from app.services import transcriber

    s = get_settings()
    return transcriber.look(data.get("caption_look") or {}, s.caption_font, s.caption_words_per_line)


def beat_volume(data: dict[str, Any]) -> float:
    vol = data.get("beat_volume")  # 0 is a real choice: silent
    return float(get_settings().beat_volume if vol is None else vol)


def _official(provider: str) -> str:
    from app.services.llm import PROVIDERS

    return PROVIDERS.get(provider, {}).get("url", "")


def _address(data: dict[str, Any], provider: str) -> str:
    """Where requests for this provider go: the saved address if it is the selected one, else its own."""
    return (data.get("llm_base_url") if provider == data.get("llm_provider") else "") or _official(provider)


def _bind_keys(data: dict[str, Any]) -> None:
    """Keys saved by older versions have no address: they belong to the one in use until now."""
    keys, urls = dict(data.get("llm_keys") or {}), dict(data.get("llm_key_urls") or {})
    if data.get("llm_api_key"):
        keys.setdefault(data["llm_provider"], data["llm_api_key"])
    for provider in keys:
        urls.setdefault(provider, _address(data, provider))
    data.update(llm_keys=keys, llm_key_urls=urls, llm_api_key="")


def _same_address(a: str, b: str) -> bool:
    def norm(url: str) -> tuple:
        p = urlsplit(url.strip())
        port = p.port or {"http": 80, "https": 443}.get(p.scheme)
        return p.scheme, p.hostname, port, p.username, p.password, p.path.rstrip("/"), p.query

    try:
        return norm(a) == norm(b)
    except ValueError:
        return False


def api_key(data: dict[str, Any], provider: str | None = None, base_url: str | None = None) -> str:
    """The stored key for a provider, but only if it may go to `base_url` (default: the address in use): the
    provider's own address, or the address the key was saved with. Anything else gets no key."""
    provider = provider or data.get("llm_provider", "none")
    data = dict(data)
    _bind_keys(data)
    key = data["llm_keys"].get(provider) or ""
    target = base_url or _address(data, provider)
    if key and any(u and _same_address(target, u) for u in (_official(provider), data["llm_key_urls"][provider])):
        return key
    return ""


def public(data: dict[str, Any]) -> dict[str, Any]:
    """What the UI may see: API keys are reported as set/unset only."""
    from app.services.llm import PROVIDERS
    from app.services.subtitles import LANGUAGES
    from app.services.transcriber import FONTS

    out = {k: v for k, v in data.items() if k not in ("llm_keys", "llm_key_urls")}
    out["beat_volume"] = beat_volume(data)
    out["llm_api_key"] = bool(api_key(data))
    out["llm_keys_set"] = sorted(k for k, v in (data.get("llm_keys") or {}).items() if v)
    out["whisper_models"] = WHISPER_MODELS
    out["caption_fonts"] = {k: v[0] for k, v in FONTS.items()}
    out["languages"] = LANGUAGES
    out["providers"] = {k: {kk: vv for kk, vv in v.items()} for k, v in PROVIDERS.items()}
    return out
