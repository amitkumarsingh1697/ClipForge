"""What AI models cost, for an estimate next to every run. Public list prices, USD per million tokens (input, output).

A model that is not here has no price: its runs show tokens only, never a guess. Free tiers, discounts and caching are
not known here, so the provider's bill can be lower.
"""
from __future__ import annotations

import re

CHECKED = "2026-12-29"
_CLAUDE = {
    "claude-fable-5-2": (8, 40), "claude-fable-5-1": (10, 50), "claude-fable-5": (10, 50),
    "claude-opus-5-6": (4, 20), "claude-opus-5-5": (4, 20), "claude-opus-5": (5, 25), "claude-opus-4-8": (5, 25),
    "claude-opus-4-7": (5, 25), "claude-opus-4-6": (5, 25),
    "claude-sonnet-5-6": (2, 10), "claude-sonnet-5-5": (2, 10), "claude-sonnet-5": (2, 10), "claude-sonnet-4-6": (3, 15),
    "claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1, 5)}
_CHATGPT = {
    "gpt-6.3-astra": (8, 40), "gpt-6.2-sol": (2, 10), "gpt-6.1-terra": (1, 5), "gpt-6-luna": (0.10, 0.50),
    "gpt-5.6-sol": (5, 30), "gpt-5.6-terra": (2, 12), "gpt-5.6-luna": (0.20, 1.20), "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25), "gpt-4.1": (2, 8), "gpt-4.1-mini": (0.40, 1.60), "gpt-4o": (2.50, 10),
    "gpt-4o-mini": (0.15, 0.60)}
_GEMINI = {
    "gemini-3.5-flash": (1.50, 9), "gemini-3.1-flash-lite": (0.25, 1.50), "gemini-3.1-pro-preview": (2, 12),
    "gemini-3-flash-preview": (0.50, 3), "gemini-2.5-pro": (1.25, 10), "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40)}
PRICES = {"claude": _CLAUDE, "chatgpt": _CHATGPT, "gemini": _GEMINI}
# Above this many input tokens the price is higher: (tokens, input, output). None: the higher price was not looked up
LONG = {"claude-haiku-5-5": (100_000, 0.50, 2.50), "gemini-3.1-pro-preview": (200_000, None, None),
        "gemini-2.5-pro": (200_000, None, None)}


def cost_micros(provider: str, model: str, tokens_in: int, tokens_out: int) -> int | None:
    """Millionths of a dollar, or None when the price is not known."""
    model = re.sub(r"-(\d{8}|\d{4}-\d\d-\d\d|latest)$", "", model)  # a dated copy costs the same
    price = PRICES.get(provider, {}).get(model)
    if model in LONG and tokens_in > LONG[model][0]:
        price = LONG[model][1:]
    if price is None or price[0] is None:
        return None
    return round(tokens_in * price[0] + tokens_out * price[1])
