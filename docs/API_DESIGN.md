# API design

Design from Phase Zero for the SaaS edition. Built so far, in `app/hosted.py` with the web app in `web/`: Identity (F-3), Workspaces with `usage` (F-12), Team, Clients without `overview` (F-5, F-9), AI (F-6), Uploads (F-7), Jobs without `events` (F-8), Brands, Projects, sources and Clips (F-10), Campaigns with assignments and `GET /work` (W-1), the clip editor (W-3). The existing endpoints stay as they are in the local edition.

## 1. Conventions

- **Base:** `/api/v1`. Tenant routes sit under `/orgs/{org_id}`. JSON, snake_case, UUIDs, UTC timestamps with offset.
- **Types:** pydantic models produce OpenAPI, and the front end's client is generated from it. CI fails when they drift.
- **Lists:** cursor pagination (`?cursor=&limit=`, at most 100), returning `{items, next_cursor}`. Filters are named query parameters.
- **Errors:** `{error: {code, message, fields?, request_id}}`. 401 not signed in, 403 no permission, 404 not found or not yours, 409 wrong state, 422 invalid, 402 plan limit, 429 slow down and 503 not available for a moment (both with `Retry-After`).
- **Safe repeats:** `Idempotency-Key` is accepted on POSTs that start work and required for publishing.
- **Edits:** `base_version` in the body on brands, clips and campaigns: the version that was edited. A stale edit gets 409, not a silent overwrite.
- **Security:** session cookie plus `X-CSRF-Token` on unsafe methods. Every route declares its permission.
- **Long work:** 202 with a job. Progress arrives over server-sent events at `/orgs/{org}/events`, with polling as fallback. This replaces fetching everything every 3 seconds.

## 2. Routes

| Area | Routes (under `/orgs/{org}` unless they start with `/`) | Stage |
|---|---|---|
| Identity | `POST /auth/register`, `/auth/login`, `/auth/logout`, `/auth/verify-email`, `/auth/password/forgot`, `/auth/password/reset` · `GET /me` · `POST /me/password` · `GET, DELETE /me/sessions` | 2 |
| Workspaces | `GET, POST /orgs` · `GET, PATCH` workspace · `GET /audit-events` · `GET /usage` | 2 |
| Team | `GET, PATCH, DELETE /members` · `GET, POST, DELETE /invitations` · `POST /invitations/accept` · `GET, POST, PATCH /roles` | 2 |
| Clients | `GET, POST /clients` · `GET, PATCH /clients/{id}` · `GET, PUT /clients/{id}/team` · `GET /clients/{id}/overview` | 2 |
| Brands | `GET, POST /clients/{id}/brands` · `GET, PATCH /brands/{id}` · `PUT, DELETE /brands/{id}/logo` (PNG) · `PUT, DELETE /brands/{id}/font` (TTF or OTF) · `POST /brands/{id}/preview` (a worker renders the look; ask for the brand again until `preview.status` is `ready`) | 2 |
| Uploads | `POST /uploads` (multipart start) · `GET /uploads/{id}` (which parts arrived) · `POST /uploads/{id}/parts` · `POST /uploads/{id}/complete` · `DELETE /uploads/{id}` | 2 |
| Projects, sources | `GET, POST /projects` · `GET, PATCH /projects/{id}` · `GET, POST /sources` (from a finished upload) · `GET, DELETE /sources/{id}` · trying again: `POST /jobs/{id}/retry`. Lists of projects, sources and clips take `q` (part of the name); sources and clips carry `progress` and their newest `job` | 2 |
| Clips | `GET /clips` · `GET, DELETE /clips/{id}` · `POST /clips/{id}/versions` · `GET /clips/{id}/versions` · `GET /clips/{id}/media` (signed URL) | 2 |
| Clip editor | `GET /clips/{id}/editing`: where an edit starts, with a small copy of the original around the clip and the captions as lines · `POST /clips/{id}/versions` saves it · `POST /clips/{id}/versions/{number}/restore` · `GET /clips/{id}/subtitles?format=srt|vtt&version=` | 4 |
| Templates | `GET, POST /templates` · `PUT, DELETE /templates/{id}`. The list has the ones that come with the app too; those can't be changed | 5 |
| Reminders, texts | `GET /clips/{id}/checks` (what to look at before it goes out) · `GET, POST /clips/{id}/texts` (posts, quote cards and ideas; without a `body` the AI writes, and the text is `writing` until a worker is done) · `PUT, DELETE /texts/{id}` · `POST /texts/{id}/rewrite` · `PUT /texts/{id}/approval` · `GET /texts/{id}/file` (Markdown) | 5 |
| AI | `GET /ai/providers` · `PUT, DELETE /ai/providers/{id}/key` · `GET /ai/providers/{id}/models` · `GET, PUT /ai/choice` (model, backup model, monthly limit in tokens) · `GET /ai/usage` (this month) · `GET /ai/runs` (every request to a model) | 2, 5 |
| Jobs | `GET /jobs` · `POST /jobs/{id}/cancel` · `POST /jobs/{id}/retry` · `GET /events` | 2 |
| Dashboard, search | `GET /dashboard`: counts, stages and clips per day, only of the clients a person may see. Each number has a list with a filter behind it (`GET /clips?made_on=`, `GET /sources?status=`, `GET /projects?stage=`). Search asks the lists of projects, sources and clips with `q`; there is no endpoint of its own | 3 |
| Campaigns, work | `GET, POST /campaigns` · `GET, PATCH /campaigns/{id}` · `GET /clients/{id}/people` (colleagues who can be given that client's work) · `GET /work` (the caller's open projects and clips, the earliest due date first) | 4 |
| Collaboration | `GET, POST /clips/{id}/comments` · `PATCH, DELETE /comments/{id}` · `PUT /clips/{id}/assignee` · `GET /notifications` · `POST /notifications/read` · `GET, PUT /notification-choices` (each member's own) | 4 |
| Review | `GET, POST /clips/{id}/approval-requests` · `DELETE /approval-requests/{id}` · `POST /approval-requests/{id}/decisions` · `GET /approvals` · `GET /approval-links` · `POST /clients/{id}/approval-links` · `DELETE /approval-links/{id}` · `POST /clips/{id}/client-decision` (an answer heard on the phone) | 4 |
| Client portal | `GET /portal` · `POST /portal/code`, `/confirm` · `POST /portal/requests/{id}/decisions`, `/comments`. The secret of the link comes in the header `X-Approval-Link`, so that no log has it · for client approvers with an account: `GET /client-review`, `POST /client-review/{id}/decisions`, `/comments` | 4 |
| Social accounts | `GET /social-accounts` (`?client_id=`; also which platforms are set up) · `POST /clients/{id}/social-accounts/sign-in` answers with the platform's address · the platform returns people to the page `/connect`, which sends `POST /social-connections/finish` · `POST /social-connections/{id}/choose` · `POST /social-accounts/{id}/check` · `DELETE /social-accounts/{id}` | 4 |
| Google Drive | `GET /drive`, `DELETE /drive` (your own sign-in) · `POST /projects/{id}/drive` (where to send the browser) · `POST /drive/finish` · `GET /projects/{id}/drive` (what Google's window needs) · `POST /projects/{id}/drive/files` (the picked ones; the answer says which were refused and why) |
| Publishing | `GET /posts?start=&end=` (the calendar; also `clip_id`, `client_id`, `campaign_id`, `platform`, `status`) · `POST /posts` (a clip for several accounts, all or none) · `PATCH /posts/{id}` (another time) · `POST /posts/{id}/cancel`, `/retry`, `/resolve` (a person says whether it is there) · `GET /social-accounts/{id}/posting` (what TikTok allows this account) · `GET /clips?review_status=approved&unplanned=true` | 4 |
| Reports | `GET/POST /reports` · `GET/DELETE /reports/{id}` · `GET /reports/{id}/pdf`, `/csv` · `GET/POST /reports/{id}/links` · `DELETE /report-links/{id}` · `GET/POST /report-schedules` · `PATCH/DELETE /report-schedules/{id}` (reports that make themselves) · for the client, with the link's secret in the header `X-Report-Link`: `GET /report`, `/report/pdf`, `/report/csv` | 4, 6 |
| Analytics | `GET /analytics/overview` (the agency's work, for its own people) · `GET /analytics/clients/{id}?days&campaign_id` (per platform, never added up) · `GET /analytics/clients/{id}/insights` and `GET /analytics/insights` (what works, for the agency's own people) · `GET /analytics/posts/{id}` (with its history). `null` means that the platform did not give the number, `known` from how many posts a sum is | 6 |
| Billing | `GET /usage` · `GET /billing` · `PUT /billing/buyer` · `POST /billing/checkout`, `/refresh`, `/cancel` (each answers with the new state) · `GET /billing/invoices/{id}/pdf` · outside a workspace: `POST /webhooks/{provider}`, checked by its signature. A paused workspace answers changes with 402 `plan_paused` | 7 |
| Leaving | `GET, POST /exports` · `POST /exports/{id}/link` · `POST /deletion` (the workspace) · for a person: `GET /me/deleted-workspaces`, `POST /me/deleted-workspaces/{id}/restore`, `POST /me/deletion` · for anybody: `GET /site` (who sells ClipForge, and its prices) | 7 |
| Admin | `POST /admin/open` with a code, then `GET /admin/overview`, `workspaces`, `people`, `payments`, `jobs`, `log`, `PUT /admin/people/{id}/blocked`, `PUT /admin/switches/{id}`. 404 for everybody else | 7 |

## 3. Three flows in detail

**Upload.** The browser asks for an upload with name, size and hash. The server checks quota and duplicates and returns signed part URLs. The browser sends parts straight to storage and can resume. `POST /sources` then makes it a video of a project and queues its job, if the client's consent is on record. The worker opens the file first and refuses what isn't a video.

**Approve.** `POST /approval-requests/{id}/decisions` with `{decision, reason?, content_hash}`. The hash is the one the reviewer was shown. If a newer version exists, the answer is 409 `version_changed` and nothing is recorded. The decision, the clip status, the audit event and the notifications are written in one transaction.

**Publish.** `POST /posts` with a clip, its version, accounts, a time and the settings each platform has. The texts are the approved version's. The server checks: permission, approval of exactly this version, the client is active, account health, platform rules (length, size, text limits). The courier takes a due post under a lease of five minutes, checks again, and sends it. The platform's ids are saved as soon as they are known. Just before the one request that makes the post appear, the approval is checked a last time and `sent` is saved. If the courier dies or an answer is lost after that, the platform is asked what became of the post before anything is sent again. If it can't say, the post becomes `needs_check`.

## 4. Limits

Starting values, adjustable per plan: sign-in 10 per 15 minutes per account and 30 per address, invitations 50 a day, wrong portal links 20 per minute per address, portal codes 10 tries per 15 minutes and 5 emails an hour per link, writes 120 per minute per user, reads 600.
