# Plans and limits

Limits were built in F-12, and payment in C-1 and C-2. All payments were tried only with a stand-in for Razorpay, never with a real account.

## Plans

| Plan | Price a month | Clients | Seats | Video minutes a month | Storage | Jobs at once |
|---|---|---|---|---|---|---|
| Free trial, 14 days | free | 5 | 5 | 300 | 50 GB | 1 |
| Creator | ₹999 | 2 | 1 | 300 | 50 GB | 1 |
| Agency Starter | ₹4,999 | 5 | 5 | 1,200 | 200 GB | 2 |
| Growth | ₹11,999 | 20 | 15 | 4,000 | 750 GB | 4 |
| Scale | ₹24,999 | 75 | 50 | 12,000 | 2,500 GB | 8 |
| Enterprise | by agreement | no limits set | | | | |
| Preview, when payments are not set up | free | 10 | 10 | 1,200 | 200 GB | 2 |
| Paused | | nothing can be added or changed | | | | |

**These prices and limits are assumptions to try out**, not decisions. They are rows in the `plans` table (`price` is in paise, before tax), so changing them needs no release. A new price counts for new subscriptions. Whoever pays already keeps theirs until they choose a plan again.

Not offered, because the prices are not decided: extra minutes or storage on top of a plan, and paying by the year.

## What is counted

| Limit | Counts | Checked |
|---|---|---|
| Clients | Every client that isn't archived | Creating a client, or bringing one back |
| Seats | Active people of the agency and their open invitations. Client-side people are free | Inviting, joining, restoring someone, moving a client-side person to an agency role |
| Video minutes | The length of each source video, once, in the calendar month of the workspace's time zone. Editing and rendering again are free. A video that fails doesn't count | Adding a video, and again when the worker opens it and knows its length |
| Storage | Uploads, source videos and finished clips. Covers and logos are too small to matter | Starting an upload, with its full size |
| Jobs at once | Running jobs. Others wait, nothing is refused | When a worker takes a job |

A request over a limit gets 402 `plan_limit` with a sentence that says what the plan includes. Nothing is deleted when a workspace is over a limit, for example after a smaller plan. It only can't add more.

`GET /orgs/{org}/usage` shows owners and admins the numbers.

## How a limit holds

- Every check locks the workspace's row first, in the same transaction that adds. A second request waits, and then sees what the first one added. `tests/test_plans.py` sends eight at once.
- `usage_records` is a ledger: the app can add rows, never change or delete them, and the same key counts once. Rendering time is recorded there too, to learn what clips cost.
- The app's database login can't change a workspace's plan or the plans.

## How paying works

- **Trial.** The first workspace of a person is free for `TRIAL_DAYS`. Their next ones start paused. Owners are told three days before the end. Choosing a plan during the trial keeps the free days.
- **Choosing a plan.** Settings, Billing. Razorpay's own page takes the payment, so no card number ever touches ClipForge. Nothing changes before Razorpay confirms it.
- **A larger plan** counts at once. The difference for the rest of the paid month is paid now, and the monthly payment starts when that month is over.
- **A smaller plan** takes over at the end of the paid month. Nothing is deleted if more is in use than it has.
- **A failed payment.** Razorpay tries again for some days. The plan goes on for 7 days, owners are told and see it on every page. Then the workspace is paused.
- **Paused** means: everything can be looked at and downloaded, and posts that were already planned still go out. Nothing can be added, edited or newly planned. Paying opens it at once.
- **Cancelling** ends the payments. What is paid can be used to its end. ClipForge doesn't pay money back by itself.
- **Invoices.** Each payment gets one, with a number that counts up without gaps in each financial year. With `SELLER_GSTIN`, 18% GST is added to the prices, split into CGST and SGST or as IGST by the buyer's state. Without it no tax is charged.

Every change of plan is a new subscription at Razorpay, and the old one is cancelled, because subscriptions paid with UPI or a bank mandate can't be changed there.

**Above ₹15,000** the rules of the Reserve Bank of India make the customer enter a one-time code for every monthly payment. Scale is above it, and people read that before they choose it. Growth stays below it, also with GST.

### Who decides which plan counts

1. Razorpay's answer to a direct question is the only truth. Its messages (webhooks) only make ClipForge ask sooner, so a lost, repeated or late one does no harm. Without any message it asks once a day.
2. The answer says from when until when a subscription counts. The database derives the plan from that (`plan_now`), or from the trial. The app's login can't write a plan.
3. What must be cancelled is written down first, then done, and repeated until Razorpay confirms it.

### To check before selling

- **An accountant:** GST registration, the service code (SAC), the contents of the invoice, and how refunds are written down. Refunds and credit notes are made by hand in Razorpay for now.
- **With a Razorpay test account:** the whole path, above all the payment of the difference (`addons` of a subscription). Razorpay documents it, but calls add-ons deprecated in another place.

## A plan by agreement

```bash
export MIGRATION_DATABASE_URL=…      # the login that owns the tables
python scripts/set_plan.py <workspace id> enterprise     # stays until it is changed here
python scripts/set_plan.py <workspace id> auto           # back to what the subscription says
```
