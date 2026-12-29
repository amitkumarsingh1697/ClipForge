"""Razorpay Subscriptions, written from razorpay.com/docs/api/payments/subscriptions (read on 29 December 2026).

Subscriptions paid with UPI or a bank mandate can't be changed there, so ClipForge never changes one: another plan is a
new subscription, and the old one is cancelled.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.config import get_settings
from app.modules.billing.provider import Event, Paid, Refused, Remote, Unavailable
from app.modules.social.platforms.base import address

API = "https://api.razorpay.com/v1"
MONTHS = 120  # the customer can stop at any time
CHECKOUT_S = 24 * 3600


def _at(seconds: Any) -> datetime | None:
    return datetime.fromtimestamp(seconds, UTC) if seconds else None


def _remote(x: dict) -> Remote:
    try:
        return Remote(x["id"], x["status"], x.get("short_url") or "", _at(x.get("current_end")))
    except KeyError as e:
        raise Unavailable("Razorpay gave an answer that ClipForge doesn't understand.") from e


class Razorpay:
    name = "razorpay"

    @staticmethod
    def configured() -> bool:
        s = get_settings()
        return bool(s.razorpay_key_id and s.razorpay_key_secret and s.razorpay_webhook_secret)

    def account(self) -> str:
        return get_settings().razorpay_key_id

    def test_mode(self) -> bool:
        return not self.account().startswith("rzp_live_")

    def _ask(self, method: str, path: str, **kw: Any) -> dict:
        s = get_settings()
        try:
            r = httpx.request(method, address(f"{API}{path}"), auth=(s.razorpay_key_id, s.razorpay_key_secret), timeout=20, **kw)
            body = r.json() if r.content else {}
        except (httpx.HTTPError, ValueError) as e:
            raise Unavailable("Razorpay could not be reached. Please try again in a few minutes.") from e
        if r.status_code in (401, 403, 429) or r.status_code >= 500:  # a wrong key is our problem, not the customer's
            raise Unavailable("Razorpay is not available right now. Please try again in a few minutes.")
        if r.status_code >= 400:
            raise Refused(str((body.get("error") or {}).get("description") or "Razorpay refused this.")[:300])
        return body

    def new_price(self, name: str, amount: int) -> str:
        return self._ask("POST", "/plans", json={"period": "monthly", "interval": 1,
                                                 "item": {"name": name, "amount": amount, "currency": "INR"}})["id"]

    def subscribe(self, price: str, start_at: datetime | None, upfront: int, upfront_name: str) -> Remote:
        more: dict[str, Any] = {}
        if start_at:
            more["start_at"] = int(start_at.timestamp())
        if upfront:
            more["addons"] = [{"item": {"name": upfront_name, "amount": upfront, "currency": "INR"}}]
        return _remote(self._ask("POST", "/subscriptions", json={
            "plan_id": price, "total_count": MONTHS, "quantity": 1, "customer_notify": True,
            "expire_by": int(time.time()) + CHECKOUT_S, **more}))

    def fetch(self, external_id: str) -> Remote:
        return _remote(self._ask("GET", f"/subscriptions/{external_id}"))

    def cancel(self, external_id: str, at_end: bool) -> None:
        self._ask("POST", f"/subscriptions/{external_id}/cancel", json={"cancel_at_cycle_end": at_end})

    def paid(self, external_id: str) -> list[Paid]:
        found, page = [], 100
        while True:
            items = self._ask("GET", "/invoices", params={"subscription_id": external_id, "count": page, "skip": len(found)}).get("items", [])
            found += items
            if len(items) < page:
                break
        return sorted((Paid(x["id"], x.get("payment_id"), x["amount_paid"], _at(x["paid_at"])) for x in found
                       if x["status"] == "paid" and x.get("amount_paid") and x.get("paid_at")), key=lambda p: p.paid_at)

    def event(self, body: bytes, headers: dict[str, str]) -> Event | None:
        right = hmac.new(get_settings().razorpay_webhook_secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(right.encode(), headers.get("x-razorpay-signature", "").encode()):
            return None
        try:
            x = json.loads(body)
            sub = ((x.get("payload") or {}).get("subscription") or {}).get("entity") or {}
            return Event((headers.get("x-razorpay-event-id") or hashlib.sha256(body).hexdigest())[:100], str(x["event"])[:100], sub.get("id"))
        except (ValueError, KeyError, AttributeError):
            return None
