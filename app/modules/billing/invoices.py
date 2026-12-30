"""Invoices for payments that arrived, with Indian GST when the seller is registered for it.

An invoice keeps the names, addresses and tax of its day. What an invoice must say is the accountant's decision:
docs/SAAS_PLANS_AND_ENTITLEMENTS.md lists what to check.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import typst
from sqlalchemy import func, select

from app.config import get_settings
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession
from app.modules.billing.models import BillingAccount, Invoice, Plan, Subscription
from app.modules.billing.provider import Paid

HERE = Path(__file__).parent
GST = 18
INDIA = ZoneInfo("Asia/Kolkata")
STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana",
    "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh",
    "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep",
    "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh"}


def tax_percent() -> int:
    return GST if get_settings().seller_gstin else 0


def with_tax(net: int) -> int:
    return net + (net * tax_percent() + 50) // 100


def _taxes(tax: int, percent: int, seller_gstin: str, buyer_state: str) -> list[list]:
    if not percent:
        return []
    if seller_gstin[:2] == buyer_state:  # shared between the state and the country
        half = tax // 2
        return [[f"CGST {percent / 2:g}%", tax - half], [f"SGST {percent / 2:g}%", half]]
    return [[f"IGST {percent}%", tax]]


def series(at: datetime) -> str:
    """Numbers start again with the financial year, on 1 April."""
    d = at.astimezone(INDIA)
    year = d.year - (d.month < 4)
    return f"CF/{year % 100:02}-{(year + 1) % 100:02}"


def add(s: TenantSession, sub: Subscription, plan: Plan, paid: Paid) -> Invoice | None:
    """None when there is one already."""
    if s.scalar(select(Invoice.id).where(Invoice.external_id == paid.external_id)):
        return None
    c, buyer = get_settings(), s.scalar(select(BillingAccount.buyer)) or {}
    net = (paid.amount * 100 + (100 + sub.tax_percent) // 2) // (100 + sub.tax_percent)
    name = series(paid.paid_at)
    first = sub.upfront and paid.amount == sub.upfront and not s.scalar(select(Invoice.id).where(Invoice.subscription_id == sub.id).limit(1))
    row = Invoice(
        id=uuid.uuid4(), subscription_id=sub.id, external_id=paid.external_id, payment_id=paid.payment_id,
        number=f"{name}/{s.scalar(func.next_invoice_number(name)):05}", net=net, total=paid.amount,
        description=f"ClipForge {plan.name}, " + ("rest of the month after changing the plan" if first else "one month"),
        taxes=_taxes(paid.amount - net, sub.tax_percent, c.seller_gstin, buyer.get("state", "")),
        seller={"name": c.seller_name or "ClipForge", "address": c.seller_address, "email": c.seller_email,
                "gstin": c.seller_gstin, "sac": c.seller_sac},
        buyer=buyer, paid_at=paid.paid_at)
    s.add(row)
    s.flush()
    return row


def pdf(ctx: Context, invoice_id: uuid.UUID) -> tuple[str, bytes]:
    """(its number, the file)"""
    with ctx.session() as s:
        row = s.get(Invoice, invoice_id)
    if row is None:
        raise ApiError(404, "not_found", "This invoice was not found.")
    return row.number, draw(row)


def draw(row: Invoice) -> bytes:
    from app.modules.billing.subscriptions import rupees

    d, state = row.paid_at.astimezone(INDIA), STATES.get(row.buyer.get("state", ""), "")
    data = {"title": "Tax invoice" if row.taxes else "Invoice", "number": row.number, "date": f"{d.day} {d:%B %Y}", "seller": row.seller,
            "buyer": row.buyer | {"state": state}, "description": row.description, "net": rupees(row.net),
            "taxes": [[name, rupees(n)] for name, n in row.taxes], "total": rupees(row.total), "payment": row.payment_id}
    return typst.compile(HERE / "invoice.typ", root=HERE, font_paths=[HERE.parent / "reports" / "fonts"], format="pdf",
                         sys_inputs={"data": json.dumps(data)})
