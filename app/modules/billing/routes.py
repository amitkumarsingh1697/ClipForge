from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.config import valid_gstin
from app.core import rate_limit
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import note_payment
from app.modules.billing import invoices, service, subscriptions
from app.modules.billing.provider import active
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input, Name, Output

log = logging.getLogger(__name__)
router = APIRouter(tags=["billing"])
ORG = "/orgs/{org_id}"
Pay = Annotated[Context, Depends(require("billing.manage"))]


# ---------------------------------------------------------------- usage
class UsageItem(BaseModel):
    what: Literal["clients", "seats", "processing_minutes", "storage_gb"]
    used: float
    limit: float | None  # none: no limit


class UsageOut(BaseModel):
    plan: str
    plan_name: str
    month_start: datetime  # for processing_minutes
    items: list[UsageItem]


@router.get(ORG + "/usage")
def get_usage(ctx: Annotated[Context, Depends(require("org.manage", "billing.manage"))]) -> UsageOut:
    now = service.standing(ctx)
    return UsageOut(plan=now.plan, plan_name=now.name, month_start=now.month_start, items=[
        UsageItem(what=k, used=v, limit=now.limits.get(k)) for k, v in now.used.items()])


# ---------------------------------------------------------------- the plan and its payment
def _state_code(v: str) -> str:
    if v not in invoices.STATES:
        raise ValueError("unknown state")
    return v


def _gstin(v: str) -> str:
    v = v.replace(" ", "").upper()
    if v and not valid_gstin(v):
        raise ValueError("This GSTIN is not valid. Please check it.")
    return v


class Buyer(Input):
    name: Name
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=400)]
    state: Annotated[str, AfterValidator(_state_code)]  # the two digits of the GST state code
    gstin: Annotated[str, Field(max_length=30), AfterValidator(_gstin)] = ""
    email: EmailStr | None = None


class PlanChange(Output):
    """What choosing this plan would mean, when it is confirmed today."""
    kind: Literal["start", "larger", "smaller", "again", "current"]
    pay_now: int  # paise, with tax
    start_at: datetime | None  # of the monthly payments. None: with this payment
    takes_over_at: datetime | None  # None: at once


class PlanOffer(BaseModel):
    id: str
    name: str
    net: int  # paise a month
    total: int  # with tax
    limits: dict[str, float]
    change: PlanChange
    asks_each_time: bool  # above the limit for payments without the customer's one-time code


class SubscriptionOut(BaseModel):
    plan: str
    total: int
    status: Literal["created", "authenticated", "active", "pending", "halted", "paused", "cancelled", "completed", "expired"]
    ending: bool  # cancelled, or replaced by the next one
    next_payment: datetime | None
    ends_at: datetime | None
    pay_url: str | None  # to pay, or to change the card


class InvoiceOut(Output):
    id: uuid.UUID
    number: str
    description: str
    total: int
    paid_at: datetime


class BillingOut(BaseModel):
    enabled: bool  # false: payments are not set up on this server
    test_mode: bool  # no real money moves
    state: Literal["ok", "trial", "past_due", "paused"]
    until: datetime | None
    plan: str
    plan_name: str
    by_agreement: bool
    tax_percent: int
    buyer: Buyer | None
    plans: list[PlanOffer]
    current: SubscriptionOut | None
    coming: SubscriptionOut | None
    checkout: SubscriptionOut | None  # its payment page is open
    invoices: list[InvoiceOut]
    states: dict[str, str]


FREE_OF_CODE = 1_500_000  # RBI's e-mandate rules of 2026: up to 15,000 rupees


def _sub(row, names: dict[str, str]) -> SubscriptionOut | None:
    if row is None:
        return None
    ending = row.cancel is not None or row.status in ("cancelled", "completed", "expired")
    next_payment = None if ending or row.status not in ("authenticated", "active") else row.start_at if row.status == "authenticated" else row.current_end
    return SubscriptionOut(plan=names.get(row.plan_id, row.plan_id), total=row.total, status=row.status, ending=ending, next_payment=next_payment,
                           ends_at=(row.entitled_until or row.keep_until or row.current_end) if ending else row.entitled_until,
                           pay_url=row.pay_url if not ending and row.status in ("created", "pending", "halted") else None)


def _billing(ctx: Context) -> BillingOut:
    p = active()
    st, plans, paid, _ = subscriptions.overview(ctx)
    with ctx.session() as s:
        state, until = subscriptions.state(s)
    names = {plan.id: plan.name for plan, _ in plans}
    return BillingOut(
        enabled=p is not None, test_mode=bool(p and p.test_mode()), state=state, until=until, plan=st.plan.id, plan_name=st.plan.name,
        by_agreement=bool(st.account and st.account.fixed_plan), tax_percent=invoices.tax_percent(),
        buyer=Buyer.model_validate(st.account.buyer) if st.account and st.account.buyer else None,
        plans=[PlanOffer(id=plan.id, name=plan.name, net=plan.price, total=invoices.with_tax(plan.price),
                         limits={k: v for k, v in plan.limits.items() if v is not None}, change=PlanChange.model_validate(change),
                         asks_each_time=invoices.with_tax(plan.price) > FREE_OF_CODE) for plan, change in plans] if p else [],
        current=_sub(st.current, names), coming=_sub(st.coming, names), checkout=_sub(st.checkout, names),
        invoices=[InvoiceOut.model_validate(x) for x in paid], states=invoices.STATES)


@router.get(ORG + "/billing")
def get_billing(ctx: Pay) -> BillingOut:
    return _billing(ctx)


@router.put(ORG + "/billing/buyer")
def set_buyer(body: Buyer, ctx: Pay) -> BillingOut:
    """Who the next invoices are for."""
    if body.gstin and body.gstin[:2] != body.state:
        raise ApiError(422, "invalid", "This GSTIN belongs to another state.", fields={"gstin": "This GSTIN belongs to another state."})
    subscriptions.set_buyer(ctx, body.model_dump())
    return _billing(ctx)


class Chosen(Input):
    plan_id: Annotated[str, Field(max_length=40)]


@router.post(ORG + "/billing/checkout")
def choose_plan(body: Chosen, ctx: Pay) -> BillingOut:
    """Makes the payment page: `checkout.pay_url`. Nothing changes before it is paid."""
    subscriptions.checkout(ctx, body.plan_id)
    return _billing(ctx)


@router.post(ORG + "/billing/refresh")
def refresh_billing(ctx: Pay) -> BillingOut:
    """Ask the payment provider whether the payment has arrived."""
    rate_limit.hit("billing-refresh", str(ctx.org_id), 120, 600)
    subscriptions.refresh(ctx)
    return _billing(ctx)


@router.post(ORG + "/billing/cancel")
def cancel_subscription(ctx: Pay) -> BillingOut:
    """No more payments. The plan stays until the end of what is paid."""
    subscriptions.stop(ctx)
    return _billing(ctx)


@router.get(ORG + "/billing/invoices/{invoice_id}/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
def get_invoice_pdf(invoice_id: uuid.UUID, ctx: Pay) -> Response:
    number, file = invoices.pdf(ctx, invoice_id)
    return Response(file, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{number.replace("/", "-")}.pdf"'})


# ---------------------------------------------------------------- what the provider tells us
@router.post("/webhooks/{provider}", include_in_schema=False)
async def payment_message(provider: str, request: Request) -> Response:
    """Checked by its signature. It has to be answered within 5 seconds, so the work is left to the courier. An error
    makes the provider send it again."""
    p = active()
    if p is None or p.name != provider:
        raise ApiError(404, "not_found", "This address doesn't exist.")
    event = p.event(await request.body(), dict(request.headers))
    if event is None:
        raise ApiError(400, "bad_request", "The signature is not valid.")
    try:
        await run_in_threadpool(note_payment, p.name, event.id, event.kind, event.subscription)
    except SQLAlchemyError:
        log.exception("a payment message could not be stored")
        raise ApiError(503, "unavailable", "Please send it again.") from None
    return Response(status_code=204)
