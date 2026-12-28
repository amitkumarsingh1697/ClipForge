# Plans and limits

Built in F-12. Payment, invoices and changing a plan yourself come in stage 7.

## Plans

| Plan | Clients | Seats | Video minutes a month | Storage | Jobs at once |
|---|---|---|---|---|---|
| Preview (every new workspace) | 10 | 10 | 1,200 | 200 GB | 2 |
| Creator | 2 | 1 | 300 | 50 GB | 1 |
| Agency Starter | 5 | 5 | 1,200 | 200 GB | 2 |
| Growth | 20 | 15 | 4,000 | 750 GB | 4 |
| Scale | 75 | 50 | 12,000 | 2,500 GB | 8 |
| Enterprise | no limits set | | | | |

**These numbers are assumptions to try out**, not decisions. They are rows in the `plans` table, so changing them needs no release. Prices are not stored yet. The ones to test are in the [roadmap](IMPLEMENTATION_ROADMAP.md).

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

## Changing a plan until stage 7

```bash
export MIGRATION_DATABASE_URL=…      # the login that owns the tables
python scripts/set_plan.py <workspace id> growth
```
