# Production readiness

Review of 30 December 2026, end of stage 8. **Result: not ready to sell.** The software does what the plan asks for and passes its tests. What is missing are things that code can't bring: a business, a domain, a server, accounts at other companies, and checks by people from outside.

How it was tested: [TEST_REPORT.md](TEST_REPORT.md). What it doesn't do: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## What has to happen, in this order

| | Step | Who | Opens the way to |
|---|---|---|---|
| 1 | Business entity, domain, business email (D-3) | Amit | everything below |
| 2 | Choose a host and set up staging with `deploy/` (D-2, F-11), a private bucket and a mail provider with sender records | Amit decides, then a day of work | trying it online |
| 3 | On staging: bring back a backup, measure speech recognition, cut the metadata address off from the workers, try an iPhone and an Android phone, a screen reader | with F-11 | letting strangers in |
| 4 | Apply for Google's verification and YouTube's API audit, Meta's business verification and app review, TikTok's audit. Each takes weeks and can be refused | Amit, with [INTEGRATION_SETUP.md](INTEGRATION_SETUP.md) | posting for clients |
| 5 | The five-client test once by hand on staging, with own test accounts on each platform | | showing it to agencies |
| 6 | Two or three real agencies use it for free, with their real videos and an AI key | | knowing whether clips, prices and limits are right |
| 7 | Razorpay account with subscriptions, the whole path with test keys, then one real payment and its refund | Amit | selling |
| 8 | A lawyer for the terms and the privacy page, then `TERMS_VERSION`. An accountant for GST, the service code and invoices | Amit | selling |
| 9 | A penetration test by somebody from outside, and fixing what they find | paid | selling |
| 10 | Decide prices and plan limits. Today they are assumptions | Amit | selling |

Steps 4, 7 and 8 can start as soon as step 1 is done.

## Definition of done

From section 26 of the plan. **Yes**: shown by a test that runs. **Stand-ins**: shown, but with stand-ins for other companies. **No**: open.

### Product

| Condition | State | Shown by |
|---|---|---|
| A new agency can register | Yes | `accounts.spec.ts`, `five-clients.spec.ts` |
| Many clients, each with their own brand and accounts | Stand-ins | `five-clients.spec.ts`: five clients, colours checked in the finished videos |
| Team members, roles, editors work together | Yes | `test_workspaces.py`, `agency.spec.ts` |
| Long videos become clips that can be edited | Yes, without a real AI model | `content.spec.ts`, `editor.spec.ts`, a one-hour video in the test report |
| Campaigns | Yes | `test_campaigns.py` |
| Clients approve | Yes | `portal.spec.ts` |
| Schedule and publish | Stand-ins | `test_posts.py`, `calendar.spec.ts` |
| Analytics and reports | Stand-ins | `test_analytics.py`, `reports.spec.ts` |

### Technical

| Condition | State | Shown by |
|---|---|---|
| Tenants are kept apart | Yes | Four layers, a sweep over every route, and the database's own rules: `test_tenancy.py`, `test_workspaces.py` |
| Accounts and roles | Yes | `test_accounts.py`, `test_workspaces.py` |
| PostgreSQL | Yes | |
| Production object storage | Stand-ins | S3 rules with moto and versitygw, no paid provider |
| Reliable workers and scheduling | Yes | `test_jobs.py`, `test_posts.py`, `test_recovery.py` |
| Secrets are protected | Yes | `test_credentials.py`, `test_jobs.py` |
| APIs are rate limited | Yes | `test_accounts.py`, `test_traffic.py` |
| Monitoring exists | Partly | `/health/work` and `/admin`. The service that writes to someone needs the online site |
| Backups and recovery | Partly | Written down, and done in CI with `scripts/check_deploy.sh`. Never on a rented server, and copies don't leave the server yet |
| CI and automated tests | Yes | `.github/workflows/ci.yml`. A release is started by hand |

### Interface

| Condition | State | Shown by |
|---|---|---|
| One look, 3D where it helps, calm where people work | Yes | [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md), checked in CI |
| The editor is usable | Yes, by our own tests | No real editor has worked with it yet |
| Real numbers, designed loading and error states | Yes | |
| Phones | Yes, in a small browser window | No real phone yet |
| Accessibility | Automated and by keyboard | No person with a screen reader yet |

### Commercial

| Condition | State |
|---|---|
| Plans, usage, limits | Yes |
| Billing | Stand-ins. No Razorpay account |
| Documentation, repeatable deployment | Yes, never on a rented server |
| A customer can start without help | Yes, by our own tests |
| Outside services set up and tested for launch | **No** |
| No critical security problem open | None known. An outside test is still to come |

## Decisions that wait for Amit

| | Decision | Until then |
|---|---|---|
| D-2 | Host and region | Put off on 29 December 2026. Nothing is online |
| D-3 | Business entity and domain | No platform approval, no payment account |
| | Prices and limits of the plans | The assumptions in [SAAS_PLANS_AND_ENTITLEMENTS.md](SAAS_PLANS_AND_ENTITLEMENTS.md) |

## On the day of launch

1. `APP_ENV` files with real values, `chmod 600`, `CREDENTIAL_KEYS` also in a second safe place.
2. `docker compose up -d --wait`, then [the steps of the deployment guide](DEPLOYMENT_GUIDE.md#one-server-with-deploy).
3. `/health` and `/health/work` in the uptime service. Stop the courier for five minutes and see that the message comes.
4. A backup made, brought to another place, and brought back on another machine.
5. Register, connect an account, post one private clip, pay the smallest plan and cancel it.
6. New accounts can be switched off at `/admin` if something goes wrong. So can video work and posting, each on its own.

## If something goes wrong

| What | First step | Then |
|---|---|---|
| Posts go to the wrong place, or twice | `/admin`: switch posting off | Look at the post's history and the courier's log. The request id in an error is in the API's log |
| A key or token leaked | Change it at the provider. For `CREDENTIAL_KEYS`: new key first in the list, restart, `python -m app.modules.credentials.rotate` | Ask agencies to connect their accounts again |
| Someone got into an account | The person ends all other sessions on "Your account" and changes the password. An administrator can block the account | The workspace's activity log shows what was done |
| One agency saw another's data | Switch the site off: `docker compose stop proxy` | Keep the logs. Tell the agencies, and the authorities as the law asks: a lawyer has to say in advance whom and how fast |
| The server is gone | A new server, the newest copy, `./restore.sh` | Files are in the bucket and are not lost |
| A bad release | The old image's name in `IMAGE`, and start again | Undo a migration only if the old code can't run with it |
