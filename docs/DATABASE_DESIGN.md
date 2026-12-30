# Database design

The full design is runnable SQL: [`schema/design_v1.sql`](schema/design_v1.sql), 37 tables. It loads on PostgreSQL 16, and [`schema/check_isolation.sql`](schema/check_isolation.sql) passes against it. It is a design, not a migration: the app does not use it yet. Alembic migrations are written from it, one roadmap item at a time. **For tables that have a migration in `migrations/versions/`, the migration is the truth**, and `tests/test_tenancy.py` repeats the isolation check on the migrated database.

```bash
createdb clipforge_design
psql -d clipforge_design -v ON_ERROR_STOP=1 -f docs/schema/design_v1.sql -f docs/schema/check_isolation.sql
```

## 1. Shape

```mermaid
erDiagram
  organizations ||--o{ memberships : has
  users ||--o{ memberships : joins
  roles ||--o{ memberships : grants
  organizations ||--o{ clients : manages
  clients ||--o{ client_assignments : "visible to"
  memberships ||--o{ client_assignments : ""
  clients ||--o{ brands : owns
  clients ||--o{ social_accounts : connects
  brands ||--o{ campaigns : ""
  campaigns ||--o{ content_projects : groups
  content_projects ||--o{ source_videos : contains
  source_videos ||--o{ clips : yields
  clips ||--o{ clip_versions : "edited as"
  clip_versions ||--o{ approval_requests : "sent for"
  approval_requests ||--o{ approval_decisions : receives
  clip_versions ||--o{ posts : "posted as"
  social_accounts ||--o{ posts : "posted to"
  posts ||--o{ analytics_snapshots : measured
```

## 2. Which stage creates what

| Stage | Tables |
|---|---|
| 2 Foundation | `users`, `sessions`, `user_tokens`, `organizations`, `roles`, `memberships`, `invitations`, `clients`, `client_assignments`, `brands`, `brand_assets`, `credentials`, `content_projects`, `source_videos`, `clips`, `clip_versions`, `transcripts`, `processing_jobs`, `audit_events`, `plans`, `usage_records` |
| 4 Agency workflows | `social_accounts`, `drive_logins`, `campaigns`, `approval_requests`, `approval_links`, `approval_decisions`, `comments`, `posts`, `analytics_snapshots`, `reports`, `report_links`, `notifications` |
| 5 AI production | `ai_runs` (0020: append-only, never what was asked or answered). The choice of models and the monthly limit are in `organizations.settings.ai`, so there is no `ai_configurations`. `templates` (0022): a name, options, and a client if it is only for one. `texts` (0023): what was written from a clip, with a `version` that every change raises and that takes an approval back |
| 6 Analytics | `post_numbers` (0024), `learned_models` (0025: one row per client, replaced every day), `report_schedules` (0026: deleted with its campaign, so that a report never becomes about everything) |
| 7 Commercial | `billing_accounts` (who the invoices are for, the trial, a plan by agreement), `subscriptions` (each choice of a plan is a row), `invoices` (append-only), `invoice_numbers`, `provider_prices`, `payment_events` (the app can't read it) (all 0027). `plan_now()` derives a workspace's plan. `workspace_exports` (0028), and for the time after a workspace: `kept_invoices` and `erased_workspaces`, which the app can't read. For the admin area (0029): `admin_keys`, `admin_events`, `switches`, `heartbeats`. `system_problems()` (0030) says what does not run, without naming anybody. The app can't write `users.is_platform_admin`, `users.disabled_at` or `sessions.admin_until`: a new column of `users` or `sessions` has to be granted to it by name |

`content_projects.campaign_id` is added with `campaigns` in stage 4, and so are `clips.editor_membership_id` and `clips.due_at` (migration 0011). `clips.work_key` and `strip_key` (0012) are the files the editor works with; they go when the original does.

## 3. Decisions worth knowing

- **Status is split in three.** Today one `status` column means rendering, review and publishing at once. Now `clips.render_status`, `clips.review_status` and `posts.status` move separately, so a clip can be live on YouTube and failed on TikTok.
- **Versions are immutable.** The runtime role may fill in the rendered files of a version, and nothing else. An edit makes a new version.
- **An approval belongs to a version and its content hash.** A newer version marks open requests `superseded` and returns the clip to review.
- **A clip goes to an account once** (`posts_once`). What stops double posts after a crash is `posts.progress`, saved before each step that can not be undone. The planned table `platform_posts` became part of `posts`, because there was exactly one for each.
- **Missing is not zero.** Analytics columns are NULL when the platform gave nothing.
- **Money** is in minor units with a currency. Usage is an append-only ledger with idempotency keys.
- **JSONB** holds only documents that are read whole (edit spec, brand kit, progress) and are validated in code. Anything filtered, sorted or joined is a column.
- **`engine_meta`** carries what the engine keeps in `meta` today, so it can move over without a rewrite. Product code must not query it. Updates merge in SQL (`engine_meta || $1`), which fixes the lost updates of B-06.
- **Deleting a client** cascades to its content. Audit rows stay, with labels instead of links.
- **Deleting a workspace** sets `deleted_at`, and every way in checks that. Only `system_orgs_erase` can delete the row, and it checks the 30 days itself. Everything else goes with it by foreign key, so a new tenant table needs its `ON DELETE CASCADE`.

## 4. Mapping from today

| Today | Target |
|---|---|
| `jobs` where `kind='source'` | `source_videos` plus an `ingest` or `live` job |
| `jobs` where `kind='clip'` | `clips`, `clip_versions`, a `render` job |
| `meta.progress`, `publish_progress` | `processing_jobs.progress` |
| `meta.youtube_id`, `instagram_id`, … | `posts` |
| `meta.views_youtube`, `views_instagram` | one `analytics_snapshots` row |
| `meta.publish_at`, `platforms` | `posts` |
| `settings.json` | `brands.kit`, `organizations.settings.ai` |
| `campaigns.json` | `campaigns` with `kind='pay_per_view'` |
| `learned.json` | `learned_models` |
| `data/secrets/*.json` | not copied: accounts are reconnected |

## 5. Operations

- Migrations run as a separate owner role, before the new code starts, and must work with the previous version of the code (add, backfill, then remove in a later release).
- CI migrates an empty database, runs the isolation check, and compares models with migrations.
- `post_numbers` has the newest numbers of each published post and when to ask again. A trigger on `posts` adds the row, whichever way a post gets published. `posts.traits` keeps what the clip was like when it went out, because clips can be edited or deleted later.
- `analytics_snapshots` and `audit_events` are the tables that grow. They get monthly partitions when they pass about 50 million rows, not before.
