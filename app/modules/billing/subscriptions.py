"""Buying a plan, changing it and ending it.

How it works:
  * A plan is always a new subscription at the payment provider, also when somebody changes theirs. The old one is
    cancelled once the new one is confirmed, never before.
  * `sync` asks the provider how a subscription stands and writes down from when until when its plan counts
    (entitled_from, entitled_until). The database derives the workspace's plan from that (plan_now).
  * What has to be cancelled is stored first and done by `sync`, which tries until the provider has confirmed it. So a
    crash or an outage can't leave a customer paying twice.
  * When a payment fails, the plan goes on for GRACE. After that the workspace is paused: nothing is deleted, and
    posts that were already planned still go out.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.core import rate_limit
from app.core.context import Context
from app.core.errors import ApiError
from app.core.tenancy import TenantSession, tenant_session, workspaces_from
from app.modules.audit.service import record
from app.modules.billing import invoices
from app.modules.billing.models import BillingAccount, Invoice, Plan, ProviderPrice, Subscription
from app.modules.billing.provider import FINAL, Paid, PaymentError, Provider, Refused, Remote, Unavailable, active
from app.modules.notifications import service as notifications
from app.modules.workspaces.models import Organization

log = logging.getLogger(__name__)
GRACE = timedelta(days=7)
AGAIN = timedelta(minutes=5)  # after a problem
LIVE = ("authenticated", "active", "pending", "halted")
OPEN_FOR = timedelta(hours=20)  # a payment page is shown again for so long. It works for 24 hours


@dataclass(frozen=True)
class _ClipForge:
    user_id: None = None
    user_label: str = "ClipForge"
    ip: None = None


def _now() -> datetime:
    return datetime.now(UTC)


def day(at: datetime, zone: str) -> str:
    from zoneinfo import ZoneInfo

    d = at.astimezone(ZoneInfo(zone))
    return f"{d.day} {d:%B %Y}"


def rupees(paise: int) -> str:
    """₹1,24,999.50, grouped as in India."""
    whole, rest = divmod(paise, 100)
    head, tail = str(whole)[:-3], str(whole)[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return "₹" + (f"{head},{tail}" if head else tail) + (f".{rest:02}" if rest else "")


def _provider() -> Provider:
    p = active()
    if p is None:
        raise ApiError(503, "not_configured", "Payments are not set up on this server.")
    return p


def _ask[T](what: Callable[[], T]) -> T:
    """For requests of people."""
    try:
        return what()
    except Unavailable as e:
        raise ApiError(502, "payments_unavailable", str(e)) from None
    except Refused as e:
        log.warning("the payment provider refused: %s", e)
        raise ApiError(502, "payments_refused", "The payment provider refused this. Please try again, or write to us.") from None


# ---------------------------------------------------------------- how things stand
@dataclass(frozen=True)
class Change:
    """What choosing a plan would mean."""
    kind: str  # start, larger, smaller, again, current
    pay_now: int
    start_at: datetime | None  # of the monthly payments. None: with the first payment, at once
    takes_over_at: datetime | None  # None: as soon as it is confirmed
    prepaid: bool


@dataclass(frozen=True)
class Standing:
    plan: Plan
    account: BillingAccount | None
    current: Subscription | None  # the one whose plan counts now
    coming: Subscription | None  # confirmed, and takes over later
    checkout: Subscription | None  # not paid yet


def _current(rows: list[Subscription], now: datetime) -> Subscription | None:
    """The same rule as plan_now in the database."""
    good = [r for r in rows if r.entitled_from and r.entitled_from <= now and (r.entitled_until is None or r.entitled_until > now)]
    return max(good, key=lambda r: (r.entitled_from, r.created_at), default=None)


def standing(s: TenantSession) -> Standing:
    now = _now()
    rows = list(s.scalars(select(Subscription).order_by(Subscription.created_at)))
    current = _current(rows, now)
    return Standing(
        s.scalar(select(Plan).join(Organization, Organization.plan_id == Plan.id)), s.scalar(select(BillingAccount)), current,
        next((r for r in rows if r.status in LIVE and r.cancel is None and r.entitled_from and r.entitled_from > now), None),
        next((r for r in reversed(rows) if r.status == "created" and r.cancel is None and r.created_at > now - OPEN_FOR), None))


def for_sale(s: TenantSession) -> list[Plan]:
    return list(s.scalars(select(Plan).where(Plan.active, Plan.price.is_not(None)).order_by(Plan.position)))


def _month_before(at: datetime) -> datetime:
    last = at.replace(day=1) - timedelta(days=1)
    return last.replace(day=min(at.day, last.day))


def change_to(st: Standing, plan: Plan, now: datetime) -> Change:
    total, cur = invoices.with_tax(plan.price), st.current

    def start(free_until: datetime | None) -> Change:
        """The rest of the trial stays free."""
        free = free_until is not None and free_until > now + timedelta(hours=1)
        return Change("start", 0 if free else total, free_until if free else None, None, False)
    if cur is None:
        return start(st.account and st.account.trial_ends_at)
    ending = cur.cancel is not None or cur.status in FINAL
    if cur.plan_id == plan.id and not ending:
        return Change("current", 0, None, None, False)
    if cur.status in ("pending", "halted"):  # nothing is paid beyond today
        return Change("again", total, None, None, False)
    if cur.status == "authenticated" and not cur.prepaid:
        return start(cur.start_at)
    paid_until = cur.entitled_until or (cur.start_at if cur.status == "authenticated" else cur.current_end)
    if paid_until is None or paid_until < now + timedelta(hours=1):
        return Change("again", total, None, None, False)
    if total > cur.total:
        left = (paid_until - now) / (paid_until - _month_before(paid_until))
        return Change("larger", max(int((total - cur.total) * min(left, 1)), 100), paid_until, None, True)
    return Change("again" if cur.plan_id == plan.id else "smaller", 0, paid_until, paid_until, False)


def state(s: TenantSession) -> tuple[str, datetime | None]:
    """What the agency's people have to know about on every page: (ok, trial, past_due or paused, until when)"""
    plan, trial = s.execute(select(Organization.plan_id, BillingAccount.trial_ends_at)
                            .outerjoin(BillingAccount, BillingAccount.org_id == Organization.id)).one()
    if plan in ("trial", "paused"):
        return plan, trial if plan == "trial" else None
    owed = s.scalar(select(Subscription.entitled_until).where(
        Subscription.past_due_since.is_not(None), Subscription.status.in_(("pending", "halted")), Subscription.entitled_until > func.now()))
    return ("past_due", owed) if owed else ("ok", None)


# ---------------------------------------------------------------- what people do
def overview(ctx: Context) -> tuple[Standing, list[tuple[Plan, Change]], list[Invoice], str]:
    with ctx.session() as s:
        st, now = standing(s), _now()
        plans = [(p, change_to(st, p, now)) for p in for_sale(s)]
        paid = list(s.scalars(select(Invoice).order_by(Invoice.paid_at.desc(), Invoice.number.desc()).limit(200)))
        return st, plans, paid, s.scalar(select(Organization.timezone))


def set_buyer(ctx: Context, buyer: dict) -> None:
    with ctx.session() as s:
        s.execute(insert(BillingAccount).values(org_id=ctx.org_id, buyer=buyer)
                  .on_conflict_do_update(index_elements=[BillingAccount.org_id], set_={"buyer": buyer}))
        record(s, ctx, "billing.buyer_changed", "workspace", ctx.org_id, name=buyer["name"])


def _price(p: Provider, s: TenantSession, plan: Plan, total: int) -> str:
    known = {"provider": p.name, "account": p.account(), "plan_id": plan.id, "total": total}
    q = select(ProviderPrice.external_id).filter_by(**known)
    if (found := s.scalar(q)) is None:
        made = _ask(lambda: p.new_price(f"ClipForge {plan.name}, monthly", total))
        s.execute(insert(ProviderPrice).values(**known, external_id=made).on_conflict_do_nothing())
        found = s.scalar(q)
    return found


def checkout(ctx: Context, plan_id: str) -> None:
    """Makes the payment page for this plan. Nothing changes before it is paid."""
    p = _provider()
    rate_limit.hit("checkout", str(ctx.org_id), 20, 3600)
    refresh(ctx)  # an earlier page may have been paid a moment ago
    with ctx.session() as s:
        st, now = standing(s), _now()
        plan = s.scalar(select(Plan).where(Plan.id == plan_id, Plan.active, Plan.price.is_not(None)))
        if plan is None:
            raise ApiError(404, "not_found", "This plan can't be bought.")
        if st.account is None or not st.account.buyer:
            raise ApiError(409, "buyer_missing", "First say who the invoices are for.")
        if st.account.fixed_plan:
            raise ApiError(409, "wrong_state", "Your plan was agreed with us directly. Write to us to change it.")
        change = change_to(st, plan, now)
        if st.coming and st.coming.plan_id == plan_id:
            raise ApiError(409, "wrong_state", "This change is already on its way.")
        if change.kind == "current":
            raise ApiError(409, "wrong_state", "This is your plan already.")
        total = invoices.with_tax(plan.price)
        old = st.checkout
        if old and (old.plan_id, old.total) == (plan_id, total) and old.created_at > now - timedelta(hours=1):
            return  # the same page is still open
        price = _price(p, s, plan, total)
    upfront = change.pay_now if change.prepaid else 0
    remote = _ask(lambda: p.subscribe(price, change.start_at, upfront, f"ClipForge {plan.name} until {day(change.start_at, 'Asia/Kolkata')}" if upfront else ""))
    with ctx.session() as s:
        s.execute(select(Organization.id).with_for_update(key_share=True))
        s.execute(update(Subscription).where(Subscription.status == "created", Subscription.cancel.is_(None))
                  .values(cancel="now", next_check_at=func.now()))
        row = Subscription(id=uuid.uuid4(), plan_id=plan_id, provider=p.name, external_id=remote.external_id, pay_url=remote.pay_url,
                           total=total, tax_percent=invoices.tax_percent(), upfront=upfront, status="created",
                           start_at=change.start_at, prepaid=change.prepaid, takes_over_at=change.takes_over_at,
                           next_check_at=now + timedelta(minutes=10), created_by=ctx.user_id)
        s.add(row)
        record(s, ctx, "billing.plan_chosen", "subscription", row.id, name=plan.name)


def refresh(ctx: Context) -> None:
    """Ask the provider now, because somebody is waiting for their payment to show up."""
    if active() is None:
        return
    with ctx.session() as s:
        ids = list(s.scalars(select(Subscription.id).where(Subscription.status == "created", Subscription.cancel.is_(None))
                             .order_by(Subscription.created_at.desc()).limit(3)))
        ids += s.scalars(select(Subscription.id).where(Subscription.status.in_(("pending", "halted"))))
    for i in ids:
        sync(ctx.org_id, i)


def stop(ctx: Context) -> None:
    """No more payments. What is paid can be used to its end."""
    with ctx.session() as s:
        s.execute(select(Organization.id).with_for_update(key_share=True))
        rows = list(s.scalars(select(Subscription).where(Subscription.status.in_((*LIVE, "created")), Subscription.cancel.is_(None))))
        if not any(r.status in LIVE for r in rows):
            raise ApiError(409, "wrong_state", "There is no subscription to cancel.")
        now, current = _now(), _current(rows, _now())
        for r in rows:
            _cancel(r, "end" if r is current else "now")
        record(s, ctx, "billing.cancelled", "subscription", (current or rows[0]).id)
        ids = [r.id for r in rows]
        log.info("subscription of %s cancelled at %s", ctx.org_id, now)
    for i in ids:
        sync(ctx.org_id, i)


def end_all(s: TenantSession) -> None:
    """The workspace is deleted. The courier tells the provider, and tries until it is confirmed."""
    rows = list(s.scalars(select(Subscription).where(Subscription.status.in_((*LIVE, "created")), Subscription.cancel.is_(None))))
    current = _current(rows, _now())
    for r in rows:
        _cancel(r, "end" if r is current else "now")


def all_ended(s: TenantSession) -> bool:
    """No more money can be taken."""
    return not s.scalar(select(func.count()).select_from(Subscription).where(
        Subscription.status.not_in(FINAL), Subscription.cancelled_at.is_(None)))


def _cancel(row: Subscription, when: str) -> None:
    """'end' keeps what is paid."""
    if when == "end" and row.status == "authenticated" and row.prepaid:
        row.keep_until = row.start_at
    row.cancel = "end" if when == "end" and row.status == "active" else "now"
    row.next_check_at = _now()


# ---------------------------------------------------------------- following the provider
def sync(org_id: uuid.UUID, sub_id: uuid.UUID) -> bool:
    """Bring one subscription up to date. Safe to repeat, and at any time. False when the provider could not be asked."""
    p = active()
    with tenant_session(org_id) as s:
        row = s.get(Subscription, sub_id)
    if p is None or row is None or row.provider != p.name:
        return False
    try:
        if row.cancel and not row.cancelled_at:
            _cancel_there(p, row)
        remote, paid = p.fetch(row.external_id), p.paid(row.external_id) if row.status != "created" else []
        if row.status == "created" and remote.status != "created":
            paid = p.paid(row.external_id)
    except PaymentError as e:
        log.warning("subscription %s could not be checked: %s", sub_id, e)
        with tenant_session(org_id) as s:
            s.execute(update(Subscription).where(Subscription.id == sub_id).values(next_check_at=_now() + AGAIN))
        return False
    with tenant_session(org_id) as s:
        zone = s.scalar(select(Organization.timezone).with_for_update(key_share=True))  # one at a time in a workspace
        _write(s, s.scalar(select(Subscription).where(Subscription.id == sub_id).execution_options(populate_existing=True)),
               remote, paid, zone, asked_to=row.cancel)
        s.flush()
        apply(s, zone)
    return True


def _cancel_there(p: Provider, row: Subscription) -> None:
    try:
        p.cancel(row.external_id, at_end=row.cancel == "end")
    except Refused as e:
        now = p.fetch(row.external_id)  # it may be over already, or our last answer got lost
        if now.status in FINAL or row.cancel == "end" and now.status == "active" and "already" in str(e).lower():
            return
        if row.cancel == "end":  # not possible any more at the end, for example in the last month
            p.cancel(row.external_id, at_end=False)
            return
        raise Unavailable(str(e)) from e


def _write(s: TenantSession, row: Subscription, remote: Remote, paid: list[Paid], zone: str, asked_to: str | None) -> None:
    now, before = s.scalar(select(func.now())), row.status  # the database's clock, which plan_now follows
    plan = s.get(Plan, row.plan_id)
    if before in FINAL or before != "created" and remote.status == "created":  # an old answer that came late
        remote = replace(remote, status=before)
    row.status, row.current_end = remote.status, remote.current_end or row.current_end
    if asked_to and row.cancel == asked_to:
        row.cancelled_at = row.cancelled_at or now
    if remote.status in LIVE and row.entitled_from is None:
        row.entitled_from = max(row.takes_over_at, now) if row.takes_over_at else now
        for other in s.scalars(select(Subscription).where(Subscription.id != row.id, Subscription.status.in_((*LIVE, "created")),
                                                          Subscription.created_at < row.created_at)):
            if other.cancel == "now" or other.cancel == "end" and row.takes_over_at:
                continue
            other.cancelled_at = None
            _cancel(other, "end" if row.takes_over_at and other.entitled_from and other.entitled_from <= now else "now")

    if remote.status in ("pending", "halted"):
        if row.past_due_since is None:
            row.past_due_since = now
            row.entitled_until = now + GRACE
            notifications.tell_owners(s, f"pay:{row.id}:{now:%Y%m%d}", f"The payment for {plan.name} did not go through. Please pay by "
                                      f"{day(row.entitled_until, zone)}, or the workspace is paused", "settings/billing")
    elif remote.status in ("authenticated", "active"):
        row.past_due_since = row.entitled_until = None
    elif remote.status != "created" and row.entitled_from:
        ours = row.cancel is not None
        end = row.keep_until or (now if row.cancel == "now" or row.past_due_since else row.current_end)
        if before not in FINAL:
            row.entitled_until = max(end or now, row.entitled_from) if not row.past_due_since else min(row.entitled_until, end)
            if not ours:
                notifications.tell_owners(s, f"ended:{row.id}", f"The subscription for {plan.name} was ended by your bank or the payment provider. "
                                          f"The plan stays until {day(row.entitled_until, zone)}", "settings/billing")
    if paid and row.entitled_from is None:
        log.error("subscription %s (%s) was paid after it was replaced: refund it", row.id, row.external_id)
    for x in paid:
        made = invoices.add(s, row, plan, x)
        if made:
            notifications.tell_owners(s, f"paid:{made.id}", f"{rupees(made.total)} paid for {plan.name}. Invoice {made.number} is ready", "settings/billing")
    row.next_check_at = _next_look(row, now)


def _next_look(row: Subscription, now: datetime) -> datetime | None:
    """Messages from the provider come sooner. This is for the ones that get lost."""
    if row.cancel and not row.cancelled_at:
        return now
    if row.status in FINAL:
        return None
    if row.status == "created":
        return now + timedelta(minutes=10)
    if row.status in ("pending", "halted"):
        return now + timedelta(hours=3)
    ends = row.start_at if row.status == "authenticated" else row.current_end
    tomorrow = now + timedelta(days=1)
    return min(tomorrow, max(ends, now) + timedelta(hours=1)) if ends else tomorrow


def apply(s: TenantSession, zone: str) -> None:
    """Put the plan in place that the subscriptions, or the trial, give right now."""
    before, after = s.execute(text("SELECT * FROM apply_plan()")).one()
    if before == after:
        return
    record(s, _ClipForge(), "billing.plan_changed", "workspace", s.org_id, before=before, after=after)
    if after == "paused":
        why = "The free trial is over" if before == "trial" else "There is no paid plan any more"
        notifications.tell_owners(s, f"paused:{_now():%Y%m%d}", f"{why}, so the workspace is paused. Nothing is deleted. Choose a plan to go on",
                                  "settings/billing")


# ---------------------------------------------------------------- for the courier
def sync_due() -> None:
    for org_id in workspaces_from("system_orgs_with_subscriptions_due"):
        with tenant_session(org_id) as s:
            due = list(s.scalars(select(Subscription.id).where(Subscription.next_check_at <= func.now()).order_by(Subscription.created_at)))
        for i in due:
            try:
                sync(org_id, i)
            except Exception:  # one customer's problem must not stop the others
                log.exception("subscription %s", i)
                with tenant_session(org_id) as s:
                    s.execute(update(Subscription).where(Subscription.id == i).values(next_check_at=_now() + AGAIN))


def follow_the_clock() -> None:
    """Trials and paid times end by themselves."""
    for org_id in workspaces_from("system_orgs_with_another_plan"):
        with tenant_session(org_id) as s:
            apply(s, s.scalar(select(Organization.timezone)))
    for org_id in workspaces_from("system_orgs_with_trials_ending"):
        with tenant_session(org_id) as s:
            ends = s.scalar(update(BillingAccount).where(BillingAccount.reminded_at.is_(None)).values(reminded_at=func.now())
                            .returning(BillingAccount.trial_ends_at))
            if ends:
                notifications.tell_owners(s, "trial-ends", f"Your free trial ends on {day(ends, s.scalar(select(Organization.timezone)))}. "
                                          "Choose a plan to go on without a break", "settings/billing")


# ---------------------------------------------------------------- a new workspace
def begin(s: TenantSession, first: Callable[[], bool]) -> None:
    """The free trial, for a person's first workspace. When nothing is sold, everybody has the Preview plan."""
    if active() is None:
        return
    days = get_settings().trial_days if first() else 0
    s.execute(insert(BillingAccount).values(org_id=s.org_id, trial_ends_at=func.now() + timedelta(days=days)))
    s.execute(text("SELECT * FROM apply_plan()"))
