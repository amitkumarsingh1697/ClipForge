"""What ClipForge needs from a payment provider. Razorpay is the first one; another one is a second file like razorpay.py.

The provider's own answer is the only truth about a subscription. Its messages (webhooks) can be lost, doubled or late,
so they only say "look again", and looking again is always safe.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

FINAL = ("cancelled", "completed", "expired")


class PaymentError(Exception):
    """The message is for people, and holds no secret."""


class Unavailable(PaymentError):
    """Not now. Asking again later can help."""


class Refused(PaymentError):
    """The provider says no to this very request."""


@dataclass(frozen=True)
class Remote:
    external_id: str
    status: str  # one of the values of subscriptions.status
    pay_url: str
    current_end: datetime | None


@dataclass(frozen=True)
class Paid:
    external_id: str
    payment_id: str | None
    amount: int
    paid_at: datetime


@dataclass(frozen=True)
class Event:
    id: str
    kind: str
    subscription: str | None


class Provider(Protocol):
    name: str

    def account(self) -> str:
        """Prices made in one account don't exist in another one."""

    def test_mode(self) -> bool: ...

    def new_price(self, name: str, amount: int) -> str:
        """A price for each month, in paise. Returns its id."""

    def subscribe(self, price: str, start_at: datetime | None, upfront: int, upfront_name: str) -> Remote:
        """Nothing is paid until the customer has been on `pay_url`. After a day unpaid, it expires by itself."""

    def fetch(self, external_id: str) -> Remote: ...

    def cancel(self, external_id: str, at_end: bool) -> None: ...

    def paid(self, external_id: str) -> list[Paid]:
        """Every payment that arrived for this subscription."""

    def event(self, body: bytes, headers: dict[str, str]) -> Event | None:
        """A message to our webhook, or None when it is not really from the provider."""


def active() -> Provider | None:
    """None: payments are not set up, and nothing is sold."""
    from app.modules.billing.razorpay import Razorpay

    return Razorpay() if Razorpay.configured() else None
