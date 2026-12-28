# API design

Design from Phase Zero for the SaaS edition. Built so far: Identity (F-3), Workspaces without `usage`, Team, Clients without `overview` (F-5, F-9) and Uploads (F-7), in `app/hosted.py`. The existing endpoints stay as they are in the local edition.

## 1. Conventions

- **Base:** `/api/v1`. Tenant routes sit under `/orgs/{org_id}`. JSON, snake_case, UUIDs, UTC timestamps with offset.
- **Types:** pydantic models produce OpenAPI, and the front end's client is generated from it. CI fails when they drift.
- **Lists:** cursor pagination (`?cursor=&limit=`, at most 100), returning `{items, next_cursor}`. Filters are named query parameters.
- **Errors:** `{error: {code, message, fields?, request_id}}`. 401 not signed in, 403 no permission, 404 not found or not yours, 409 wrong state, 422 invalid, 402 plan limit, 429 slow down (with `Retry-After`).
- **Safe repeats:** `Idempotency-Key` is accepted on POSTs that start work and required for publishing.
- **Edits:** `If-Match` with the version on brands, clips and campaigns. A stale edit gets 409, not a silent overwrite.
- **Security:** session cookie plus `X-CSRF-Token` on unsafe methods. Every route declares its permission.
- **Long work:** 202 with a job. Progress arrives over server-sent events at `/orgs/{org}/events`, with polling as fallback. This replaces fetching everything every 3 seconds.

## 2. Routes

| Area | Routes (under `/orgs/{org}` unless they start with `/`) | Stage |
|---|---|---|
| Identity | `POST /auth/register`, `/auth/login`, `/auth/logout`, `/auth/verify-email`, `/auth/password/forgot`, `/auth/password/reset` · `GET /me` · `POST /me/password` · `GET, DELETE /me/sessions` | 2 |
| Workspaces | `GET, POST /orgs` · `GET, PATCH` workspace · `GET /audit-events` · `GET /usage` | 2 |
| Team | `GET, PATCH, DELETE /members` · `GET, POST, DELETE /invitations` · `POST /invitations/accept` · `GET, POST, PATCH /roles` | 2 |
| Clients | `GET, POST /clients` · `GET, PATCH /clients/{id}` · `GET, PUT /clients/{id}/team` · `GET /clients/{id}/overview` | 2 |
| Brands | `GET, POST /clients/{id}/brands` · `GET, PATCH /brands/{id}` · `POST /brands/{id}/assets` | 2 |
| Uploads | `POST /uploads` (multipart start) · `GET /uploads/{id}` (which parts arrived) · `POST /uploads/{id}/parts` · `POST /uploads/{id}/complete` · `DELETE /uploads/{id}` | 2 |
| Projects, sources | `GET, POST /projects` · `GET, PATCH /projects/{id}` · `GET, POST /sources` · `POST /sources/{id}/retry` | 2 |
| Clips | `GET /clips` · `GET /clips/{id}` · `POST /clips/{id}/versions` · `GET /clips/{id}/versions` · `GET /clips/{id}/media` (signed URL) | 2 |
| Jobs | `GET /jobs` · `POST /jobs/{id}/cancel` · `POST /jobs/{id}/retry` · `GET /events` | 2 |
| Dashboard, search | `GET /dashboard` · `GET /search` | 3 |
| Campaigns | `GET, POST /campaigns` · `GET, PATCH /campaigns/{id}` | 4 |
| Collaboration | `GET, POST /clips/{id}/comments` · `PUT /clips/{id}/assignee` · `GET, PATCH /notifications` | 4 |
| Review | `POST /clips/{id}/approval-requests` · `POST /approval-requests/{id}/decisions` · `GET /approvals` · `POST, DELETE /approval-links` | 4 |
| Client portal | `GET /portal/{token}` · `POST /portal/{token}/verify` · `POST /portal/{token}/decisions` · `POST /portal/{token}/comments` | 4 |
| Accounts | `GET /clients/{id}/accounts` · `POST /clients/{id}/accounts/{platform}/connect` · `GET /oauth/{platform}/callback` · `DELETE /accounts/{id}` | 4 |
| Publishing | `GET /calendar` · `POST /posts` · `PATCH /posts/{id}` (reschedule) · `POST /posts/{id}/cancel`, `/retry`, `/resolve` | 4 |
| Reports | `GET /analytics/{scope}` · `POST /reports` · `GET /reports/{id}` | 4 basic, 6 full |
| Live | `POST /live` · `GET /live/{id}` · `POST /live/{id}/stop` | 5 |
| Billing | `GET /subscription` · `POST /subscription/checkout` · `POST /webhooks/{provider}` | 7 |
| Admin | `/admin/…`, platform administrators with MFA only | 7 |

## 3. Three flows in detail

**Upload.** The browser asks for an upload with name, size and hash. The server checks quota and duplicates and returns signed part URLs. The browser sends parts straight to storage and can resume. On completion the server probes the file and only then creates the source and its job.

**Approve.** `POST /approval-requests/{id}/decisions` with `{decision, reason?, content_hash}`. The hash is the one the reviewer was shown. If a newer version exists, the answer is 409 `version_changed` and nothing is recorded. The decision, the clip status, the audit event and the notifications are written in one transaction.

**Publish.** `POST /posts` with a version, accounts, time and copy per platform. The server checks, in this order: permission, required approvals for exactly this version, account health, platform rules (length, size, text limits), plan limits. The approval is checked again at the moment of publishing, because it may have been withdrawn since.

## 4. Limits

Starting values, adjustable per plan: sign-in 10 per 15 minutes per account and 30 per address, invitations 50 a day, portal token checks 20 per minute per address, writes 120 per minute per user, reads 600.
