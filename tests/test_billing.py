"""C-1 and C-2: trials, payments, changes of plan, failed payments and invoices, with a stand-in for Razorpay."""
import json
from datetime import UTC, datetime

import pytest
from pg import ROOT, database, db  # noqa: F401
from test_social import double, double_url  # noqa: F401
from test_workspaces import agency, client, hire, person  # noqa: F401
from web import api, browser, code, mails, outbox, post, sql  # noqa: F401

from app.config import get_settings, valid_gstin
from app.modules.billing import invoices, subscriptions
from app.modules.notifications import service as notifications

BUYER = {"name": "Nova Media", "address": "4 MG Road\nPune 411001", "state": "27"}
SELLER_GSTIN = "29ABCDE1234F1ZW"


@pytest.fixture
def shop(double_url, api, db, monkeypatch):
    """Payments are set up, and Razorpay's stand-in runs."""
    for k, v in {**double.RAZORPAY, **double.SELLER, "PLATFORMS_TEST_URL": double_url, "NOTICE_DELAY_S": "0"}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    double.reset()
    sql(db, "DELETE FROM provider_prices")  # the stand-in has forgotten them
    return double.w


@pytest.fixture
def boss(shop, agency):
    p = agency()
    p.ok("PUT", "/billing/buyer", **BUYER)
    return p


def look(p, db):
    """The courier's work: everything is asked again, and the clock is followed."""
    sql(db, "UPDATE subscriptions SET next_check_at = now() WHERE next_check_at IS NOT NULL")
    subscriptions.sync_due()
    subscriptions.follow_the_clock()
    return p.get("/billing")


def choose(p, plan):
    return p.ok("POST", "/billing/checkout", plan_id=plan)["checkout"]


def newest():
    return list(double.w.subs)[-1]


def buy(p, plan):
    choose(p, plan)
    double.pay(newest())
    return p.ok("POST", "/billing/refresh")


def days_pass(db, days):
    """Everything that was dated is now this much older."""
    ago = f"interval '{days} days'"
    for table, columns in {"billing_accounts": ["trial_ends_at"], "subscriptions": [
            "start_at", "takes_over_at", "current_end", "past_due_since", "keep_until", "entitled_from", "entitled_until", "created_at"]}.items():
        sql(db, f"UPDATE {table} SET " + ", ".join(f"{c} = {c} - {ago}" for c in columns))
    for sub in double.w.subs.values():
        for k in ("start_at", "current_start", "current_end"):
            sub[k] = sub[k] and sub[k] - days * 86400


def no_trial(p, db):
    days_pass(db, 15)
    assert look(p, db)["state"] == "paused"


def offer(b, plan):
    return next(x for x in b["plans"] if x["id"] == plan)


def told(p):
    return [n["text"] for n in p.get("/notifications")["items"] if n["kind"] == "billing"]


def at(iso):
    return datetime.fromisoformat(iso)


def near(iso, days, slack=0.1):
    return abs((at(iso) - datetime.now(UTC)).total_seconds() / 86400 - days) < slack


def alive():
    return [s for s in double.w.subs.values() if s["status"] in ("authenticated", "active", "pending") and not s.get("_cancel_at_end")]


# ---------------------------------------------------------------- without payments
def test_without_a_payment_provider_nothing_is_sold_and_nobody_is_locked_out(agency):
    p = agency()
    b = p.get("/billing")
    assert (b["enabled"], b["plan"], b["state"], b["plans"]) == (False, "preview", "ok", [])
    assert code(p("POST", "/billing/checkout", plan_id="growth")) == (503, "not_configured")
    subscriptions.follow_the_clock()
    assert p.get("/billing")["plan"] == "preview"
    assert post(p.c, "/webhooks/razorpay").status_code == 404


# ---------------------------------------------------------------- the trial
def test_the_trial_ends_with_a_warning_and_nothing_is_deleted(boss, db, outbox):
    b = boss.get("/billing")
    assert (b["state"], b["plan"], b["test_mode"]) == ("trial", "trial", True) and near(b["until"], 14)
    client(boss, "Acme")
    days_pass(db, 12)
    look(boss, db), look(boss, db)
    assert len(told(boss)) == 1 and "free trial ends on" in told(boss)[0]
    days_pass(db, 3)
    assert look(boss, db)["state"] == "paused" and boss.get()["plan_state"] == "paused"
    assert "is paused" in told(boss)[0] and len(told(boss)) == 2
    assert [c["name"] for c in boss.get("/clients")["items"]] == ["Acme"]
    r = boss("POST", "/clients", name="Bolt")
    assert code(r) == (402, "plan_paused") and "Settings" in r.json()["error"]["message"]
    notifications.send_due()
    assert any("paused" in m["Subject"] or "things for you" in m["Subject"] for m in mails(outbox))


def test_one_trial_for_each_person(boss):
    r = post(boss.c, "/orgs", name="Second").json()
    assert r["plan_state"] == "paused"


def test_the_app_cannot_give_a_trial_or_a_plan(boss):
    from sqlalchemy import text
    from sqlalchemy.exc import ProgrammingError

    from app.core.tenancy import tenant_session

    for query in ("UPDATE billing_accounts SET trial_ends_at = now() + interval '9 years'", "UPDATE billing_accounts SET fixed_plan = 'scale'",
                  "UPDATE invoices SET total = 1", "DELETE FROM invoices", "SELECT * FROM payment_events", "UPDATE provider_prices SET total = 1",
                  "UPDATE invoice_numbers SET last = 0"):
        with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(boss.org_uuid) as s:
            s.execute(text(query))


# ---------------------------------------------------------------- buying
def test_buying_after_the_trial(boss, db):
    no_trial(boss, db)
    b = boss.get("/billing")
    assert offer(b, "starter")["change"] | {"kind": "start"} == {"kind": "start", "pay_now": 499900, "start_at": None, "takes_over_at": None}
    page = choose(boss, "starter")
    assert page["pay_url"].endswith(newest()) and page["status"] == "created"
    assert boss.ok("POST", "/billing/refresh")["state"] == "paused"  # nothing is paid yet
    double.pay(newest())
    b = boss.ok("POST", "/billing/refresh")
    assert (b["state"], b["plan"], b["checkout"]) == ("ok", "starter", None) and near(b["current"]["next_payment"], 30)
    assert [(i["number"][-5:], i["total"]) for i in b["invoices"]] == [("00001", 499900)]
    client(boss, "Acme")
    boss.ok("POST", "/billing/refresh"), look(boss, db)
    assert len(boss.get("/billing")["invoices"]) == 1
    r = boss("GET", f"/billing/invoices/{b['invoices'][0]['id']}/pdf")
    assert r.content.startswith(b"%PDF") and "CF-" in r.headers["content-disposition"]
    assert "₹4,999 paid for Agency Starter" in told(boss)[0]


def test_buying_during_the_trial_keeps_the_free_days(boss, db):
    change = offer(boss.get("/billing"), "growth")["change"]
    assert change["pay_now"] == 0 and near(change["start_at"], 14)
    b = buy(boss, "growth")
    assert (b["plan"], b["state"], b["invoices"]) == ("growth", "ok", []) and near(b["current"]["next_payment"], 14)
    days_pass(db, 14.01)
    double.charge(newest())
    b = look(boss, db)
    assert b["plan"] == "growth" and len(b["invoices"]) == 1 and near(b["current"]["next_payment"], 30)


def test_a_plan_needs_an_invoice_address_and_must_be_for_sale(shop, agency):
    p = agency()
    assert code(p("POST", "/billing/checkout", plan_id="starter")) == (409, "buyer_missing")
    p.ok("PUT", "/billing/buyer", **BUYER)
    for wrong in ("enterprise", "preview", "nope"):
        assert code(p("POST", "/billing/checkout", plan_id=wrong)) == (404, "not_found")
    assert code(p("PUT", "/billing/buyer", **BUYER, gstin="27AAPFU0939F1ZW"))[0] == 422
    assert code(p("PUT", "/billing/buyer", **BUYER, gstin=SELLER_GSTIN))[0] == 422  # of another state
    assert code(p("PUT", "/billing/buyer", **BUYER | {"state": "99"}))[0] == 422


def test_only_the_newest_payment_page_stays_open(boss, db):
    first = choose(boss, "starter")
    assert choose(boss, "starter")["pay_url"] == first["pay_url"]  # the same one
    old = newest()
    choose(boss, "growth")
    look(boss, db)
    assert double.w.subs[old]["status"] == "cancelled" and len(double.w.subs) == 2


def test_only_owners_see_and_change_the_payment(boss, hire):
    admin = hire(boss, "ada", "admin")
    for method, path in (("GET", "/billing"), ("POST", "/billing/cancel"), ("POST", "/billing/checkout")):
        assert admin(method, path).status_code == 403
    assert admin.get("/usage")["plan"] == "trial" and admin.get()["plan_state"] == "trial"
    vic = hire(boss, "vic", "viewer")
    assert vic.get()["plan_state"] == "ok"  # no business of the client's people


# ---------------------------------------------------------------- another plan
def test_a_larger_plan_starts_at_once_and_costs_the_difference(boss, db):
    no_trial(boss, db)
    buy(boss, "starter")
    old = newest()
    days_pass(db, 15)
    change = offer(look(boss, db), "growth")["change"]
    assert change["kind"] == "larger" and near(change["start_at"], 15) and abs(change["pay_now"] - 350000) < 15000
    b = buy(boss, "growth")
    assert b["plan"] == "growth" and near(b["current"]["next_payment"], 15) and abs(b["invoices"][0]["total"] - 350000) < 15000
    look(boss, db)
    assert double.w.subs[old]["status"] == "cancelled" and len(alive()) == 1
    # and again a larger one, in the same month
    b = buy(boss, "scale")
    assert b["plan"] == "scale" and abs(b["invoices"][0]["total"] - 650000) < 25000
    look(boss, db)
    assert len(alive()) == 1
    days_pass(db, 15.01)
    double.charge(newest())
    b = look(boss, db)
    assert b["plan"] == "scale" and b["invoices"][0]["total"] == 2499900 and near(b["current"]["next_payment"], 30)


def test_a_smaller_plan_waits_for_the_end_of_the_paid_month(boss, db):
    no_trial(boss, db)
    buy(boss, "growth")
    old = newest()
    change = offer(boss.get("/billing"), "starter")["change"]
    assert (change["kind"], change["pay_now"]) == ("smaller", 0) and near(change["takes_over_at"], 30)
    b = buy(boss, "starter")
    assert b["plan"] == "growth" and b["coming"]["plan"] == "Agency Starter" and len(b["invoices"]) == 1
    b = look(boss, db)
    assert double.w.subs[old]["_cancel_at_end"] and b["plan"] == "growth" and b["current"]["ending"]
    assert code(boss("POST", "/billing/checkout", plan_id="starter")) == (409, "wrong_state")
    days_pass(db, 30.01)
    double.end(old)
    double.charge(newest())
    b = look(boss, db)
    assert (b["plan"], b["coming"], b["state"]) == ("starter", None, "ok") and len(alive()) == 1


def test_changing_back_before_the_smaller_plan_starts(boss, db):
    no_trial(boss, db)
    buy(boss, "growth"), buy(boss, "starter"), look(boss, db)
    b = buy(boss, "growth")
    assert b["plan"] == "growth" and b["coming"]["plan"] == "Growth"
    look(boss, db)
    assert len(alive()) == 1  # starter is gone, and the first growth ends with its month


def test_a_smaller_plan_after_a_larger_one_in_the_same_month(boss, db):
    """The larger plan is paid until its first full payment, which never comes."""
    no_trial(boss, db)
    buy(boss, "starter"), buy(boss, "growth"), look(boss, db)
    buy(boss, "creator")
    b = look(boss, db)
    assert b["plan"] == "growth" and b["coming"]["plan"] == "Creator" and len(alive()) == 1
    days_pass(db, 30.01)
    double.charge(newest())
    assert look(boss, db)["plan"] == "creator"


# ---------------------------------------------------------------- ending
def test_cancelling_keeps_what_is_paid(boss, db):
    no_trial(boss, db)
    buy(boss, "starter")
    b = boss.ok("POST", "/billing/cancel")
    assert b["plan"] == "starter" and b["current"]["ending"] and near(b["current"]["ends_at"], 30) and not alive()
    assert code(boss("POST", "/billing/cancel")) == (409, "wrong_state")
    days_pass(db, 30.01)
    double.end(newest())
    b = look(boss, db)
    assert (b["state"], b["current"]) == ("paused", None)
    assert buy(boss, "starter")["state"] == "ok"  # and back


def test_cancelling_during_the_trial_gives_the_trial_back(boss, db):
    buy(boss, "scale")
    b = boss.ok("POST", "/billing/cancel")
    assert (b["state"], b["plan"]) == ("trial", "trial") and not alive()


def test_ended_at_the_bank(boss, db):
    no_trial(boss, db)
    buy(boss, "starter")
    double.end(newest())
    b = look(boss, db)
    assert b["plan"] == "starter" and "ended by your bank" in told(boss)[0]
    days_pass(db, 30.01)
    assert look(boss, db)["state"] == "paused"


# ---------------------------------------------------------------- payments that fail
def test_a_failed_payment_has_days_of_grace(boss, db):
    no_trial(boss, db)
    buy(boss, "starter")
    days_pass(db, 30)
    double.charge(newest(), works=False)
    b = look(boss, db)
    assert (b["plan"], b["state"]) == ("starter", "past_due") and near(b["until"], 7) and b["current"]["pay_url"]
    until = b["until"]
    client(boss, "Acme")
    assert look(boss, db)["until"] == until  # asking again gives no more time
    assert sum("did not go through" in t for t in told(boss)) == 1
    days_pass(db, 7.01)
    assert look(boss, db)["state"] == "paused"
    double.pay(newest())  # with another card
    b = look(boss, db)
    assert (b["state"], b["plan"]) == ("ok", "starter") and len(b["invoices"]) == 2
    assert boss("POST", "/clients", name="Bolt").status_code == 201


def test_another_plan_instead_of_the_failed_payment(boss, db):
    no_trial(boss, db)
    buy(boss, "growth")
    days_pass(db, 30)
    double.charge(newest(), works=False)
    old = newest()
    assert offer(look(boss, db), "creator")["change"]["pay_now"] == 99900
    b = buy(boss, "creator")
    look(boss, db)
    assert (b["plan"], b["state"]) == ("creator", "ok") and double.w.subs[old]["status"] == "cancelled"


# ---------------------------------------------------------------- when things go wrong
def test_an_outage_never_leaves_two_subscriptions(boss, db):
    no_trial(boss, db)
    buy(boss, "starter")
    old = newest()
    choose(boss, "growth")
    double.pay(newest())
    w = double.w
    boss.ok("POST", "/billing/refresh")
    w.down.add("api.razorpay.com")  # just before the old one is cancelled
    assert look(boss, db)["plan"] == "growth" and w.subs[old]["status"] == "active"
    assert code(boss("POST", "/billing/checkout", plan_id="scale")) == (502, "payments_unavailable")
    w.down.clear()
    w.lose_answer.add("cancel")
    look(boss, db)
    assert look(boss, db)["plan"] == "growth" and w.subs[old]["status"] == "cancelled" and len(alive()) == 1


def test_a_lost_answer_leaves_only_an_unpaid_page(boss, db):
    double.w.lose_answer.add("subscribe")
    assert code(boss("POST", "/billing/checkout", plan_id="starter"))[0] == 502
    assert boss.get("/billing")["checkout"] is None
    buy(boss, "starter")
    assert boss.get("/billing")["plan"] == "starter"


def test_an_old_answer_changes_nothing(boss, db):
    """Two checks at once: the slower one brings what was true before the payment."""
    from app.core.tenancy import tenant_session
    from app.modules.billing.models import Subscription
    from app.modules.billing.provider import Remote

    no_trial(boss, db)
    buy(boss, "starter")
    with tenant_session(boss.org_uuid) as s:
        row = s.query(Subscription).one()
        subscriptions._write(s, row, Remote(row.external_id, "created", "", None), [], "Asia/Kolkata", None)
        assert row.status == "active"


# ---------------------------------------------------------------- messages from Razorpay
def send(p, body, signature=None, event="evt_1"):
    import hashlib
    import hmac
    raw = json.dumps(body).encode()
    right = hmac.new(b"r-hook", raw, hashlib.sha256).hexdigest()
    headers = {"X-Razorpay-Signature": right if signature is None else signature, "x-razorpay-event-id": event, "Origin": "https://razorpay.com"}
    return p.c.post("/api/v1/webhooks/razorpay", content=raw, headers=headers).status_code


def test_messages_only_make_us_look(boss, db):
    no_trial(boss, db)
    choose(boss, "starter")
    sub = newest()
    sql(db, "UPDATE subscriptions SET next_check_at = now() + interval '1 day'")
    lie = {"event": "subscription.charged", "payload": {"subscription": {"entity": {"id": sub, "status": "active"}}}}
    assert send(boss, lie, signature="0" * 64) == 400 and send(boss, lie, signature="") == 400
    subscriptions.sync_due()
    assert send(boss, lie) == 204
    subscriptions.sync_due()
    assert boss.get("/billing")["state"] == "paused"  # Razorpay itself says that nothing is paid
    double.pay(sub)
    assert send(boss, lie) == 204  # the same message again does nothing
    subscriptions.sync_due()
    assert boss.get("/billing")["state"] == "paused"
    assert send(boss, lie, event="evt_2") == 204
    subscriptions.sync_due()
    assert boss.get("/billing")["plan"] == "starter"
    assert send(boss, {"event": "payment.captured", "payload": {}}, event="evt_3") == 204
    assert send(boss, {"event": "subscription.charged", "payload": {"subscription": {"entity": {"id": "sub_other"}}}}, event="evt_4") == 204
    assert sql(db, "SELECT count(*) FROM payment_events") == [(4,)]


def test_another_agency_sees_none_of_it(boss, agency, db):
    no_trial(boss, db)
    invoice = buy(boss, "starter")["invoices"][0]["id"]
    other = agency("other")
    assert other.get("/billing")["invoices"] == [] and other.get("/billing")["plan"] == "trial"
    assert other("GET", f"/billing/invoices/{invoice}/pdf").status_code == 404
    other.ok("PUT", "/billing/buyer", **BUYER)
    buy(other, "growth")
    assert boss.get("/billing")["plan"] == "starter"


def test_a_plan_given_by_hand_stays(boss, db):
    from scripts.set_plan import set_plan

    set_plan(db.migrator, boss.org_uuid, "enterprise")
    days_pass(db, 20)
    b = look(boss, db)
    assert (b["plan"], b["state"], b["by_agreement"]) == ("enterprise", "ok", True)
    assert code(boss("POST", "/billing/checkout", plan_id="starter")) == (409, "wrong_state")
    set_plan(db.migrator, boss.org_uuid, "auto")
    assert boss.get("/billing")["state"] == "paused"


# ---------------------------------------------------------------- tax
def test_gst(boss, db, monkeypatch):
    monkeypatch.setenv("SELLER_GSTIN", SELLER_GSTIN)
    get_settings.cache_clear()
    no_trial(boss, db)
    b = boss.get("/billing")
    assert offer(b, "growth")["total"] == 1415882 and not offer(b, "growth")["asks_each_time"] and offer(b, "scale")["asks_each_time"]
    buy(boss, "starter")
    assert sql(db, "SELECT net, total, taxes FROM invoices") == [(499900, 589882, [["IGST 18%", 89982]])]
    assert invoices._taxes(89983, 18, SELLER_GSTIN, "29") == [["CGST 9%", 44992], ["SGST 9%", 44991]]


def test_numbers_and_rupees():
    assert valid_gstin("27AAPFU0939F1ZV") and not valid_gstin("27AAPFU0939F1ZW") and valid_gstin(SELLER_GSTIN)
    assert invoices.series(datetime(2027, 3, 31, 18, 29, tzinfo=UTC)) == "CF/26-27"
    assert invoices.series(datetime(2027, 3, 31, 18, 31, tzinfo=UTC)) == "CF/27-28"
    assert [subscriptions.rupees(x) for x in (100, 99950, 499900, 12345600, 1234567800)] == ["₹1", "₹999.50", "₹4,999", "₹1,23,456", "₹1,23,45,678"]
