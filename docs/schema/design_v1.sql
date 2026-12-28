-- ClipForge SaaS schema, design v1 (Phase Zero).
-- This is the DESIGN the Alembic migrations of stage 2 onwards are written from. It is not applied by the app.
-- It loads on PostgreSQL 16 and docs/schema/check_isolation.sql passes against it. See docs/DATABASE_DESIGN.md.
--
-- Rules every tenant-owned table follows:
--   * org_id NOT NULL, and UNIQUE (org_id, id) so children can use composite foreign keys;
--   * a child references its parent by (org_id, parent_id), so a row can never point into another tenant;
--   * row-level security is ENABLED and FORCED, keyed on the transaction setting app.org_id.

CREATE EXTENSION IF NOT EXISTS citext;

-- ============================================================ global (not tenant-owned)
CREATE TABLE users (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email             citext NOT NULL UNIQUE,
    name              text NOT NULL,
    password_hash     text,                       -- argon2id; NULL for Google-only users
    email_verified_at timestamptz,
    google_sub        text UNIQUE,
    totp_secret_enc   bytea,                      -- MFA, encrypted like OAuth credentials
    is_platform_admin boolean NOT NULL DEFAULT false,
    disabled_at       timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE sessions (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    token_hash   bytea NOT NULL UNIQUE,           -- sha256 of the cookie value; the value itself is never stored
    ip           inet,
    user_agent   text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    revoked_at   timestamptz
);
CREATE INDEX ON sessions (user_id) WHERE revoked_at IS NULL;

CREATE TABLE user_tokens (                        -- email verification and password reset, single use
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    purpose    text NOT NULL CHECK (purpose IN ('verify_email', 'reset_password')),
    token_hash bytea NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    used_at    timestamptz
);

CREATE TABLE plans (                              -- configurable: prices and limits are data, not code
    id           text PRIMARY KEY,
    name         text NOT NULL,
    prices       jsonb NOT NULL DEFAULT '[]',     -- [{currency, interval, amount_minor, provider, provider_price_id}]
    entitlements jsonb NOT NULL DEFAULT '{}',     -- {clients_max, seats_max, processing_minutes, storage_gb, ...}
    active       boolean NOT NULL DEFAULT true
);

-- ============================================================ tenant and access
CREATE TABLE organizations (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name           text NOT NULL,
    slug           citext NOT NULL UNIQUE,
    logo_key       text,
    brand_colors   jsonb NOT NULL DEFAULT '{}',
    timezone       text NOT NULL DEFAULT 'Asia/Kolkata',
    settings       jsonb NOT NULL DEFAULT '{}',   -- validated by a pydantic model, never free-form
    retention_days integer NOT NULL DEFAULT 90 CHECK (retention_days > 0),
    created_at     timestamptz NOT NULL DEFAULT now(),
    deleted_at     timestamptz
);

CREATE TABLE roles (                              -- 8 system roles are seeded per workspace; permissions are editable
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    key         text NOT NULL,                    -- owner, admin, account_manager, content_manager, editor, ...
    name        text NOT NULL,
    permissions text[] NOT NULL DEFAULT '{}',
    all_clients boolean NOT NULL DEFAULT false,   -- false: only clients listed in client_assignments
    is_external boolean NOT NULL DEFAULT false,   -- client-side people: not a paid seat, portal only
    is_system   boolean NOT NULL DEFAULT false,
    UNIQUE (org_id, id), UNIQUE (org_id, key)
);

CREATE TABLE memberships (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    role_id    uuid NOT NULL,
    status     text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id), UNIQUE (org_id, user_id),
    FOREIGN KEY (org_id, role_id) REFERENCES roles (org_id, id)
);
CREATE INDEX ON memberships (user_id);

CREATE TABLE clients (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id            uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    name              text NOT NULL,
    company           text,
    logo_key          text,
    website           text,
    timezone          text,
    preferences       jsonb NOT NULL DEFAULT '{}',
    approval_policy   jsonb NOT NULL DEFAULT '{"internal": true, "client": true}',
    rights_attested_by uuid REFERENCES users ON DELETE SET NULL,  -- client authorised processing and publishing
    rights_attested_at timestamptz,
    status            text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'archived')),
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id)
);
CREATE INDEX ON clients (org_id, status, name);

CREATE TABLE client_assignments (                 -- which members may see which clients
    org_id        uuid NOT NULL,
    client_id     uuid NOT NULL,
    membership_id uuid NOT NULL,
    PRIMARY KEY (org_id, client_id, membership_id),
    FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, membership_id) REFERENCES memberships (org_id, id) ON DELETE CASCADE
);
CREATE INDEX ON client_assignments (org_id, membership_id);

CREATE TABLE invitations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    email       citext NOT NULL,
    role_id     uuid NOT NULL,
    client_ids  uuid[] NOT NULL DEFAULT '{}',     -- re-checked against clients when accepted
    token_hash  bytea NOT NULL UNIQUE,
    invited_by  uuid REFERENCES users ON DELETE SET NULL,
    expires_at  timestamptz NOT NULL,
    accepted_at timestamptz,
    revoked_at  timestamptz,
    UNIQUE (org_id, id),
    FOREIGN KEY (org_id, role_id) REFERENCES roles (org_id, id)
);
CREATE UNIQUE INDEX invitations_open ON invitations (org_id, email) WHERE accepted_at IS NULL AND revoked_at IS NULL;

-- ============================================================ brand and publishing accounts
CREATE TABLE brands (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL,
    client_id  uuid NOT NULL,
    name       text NOT NULL,
    kit        jsonb NOT NULL DEFAULT '{}',       -- colours, fonts, caption preset, watermark, CTA, aspect ratios
    voice      jsonb NOT NULL DEFAULT '{}',       -- tone, audience, vocabulary, banned phrases, languages
    kit_version integer NOT NULL DEFAULT 1,       -- renders record the version they used
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id), UNIQUE (org_id, client_id, id), UNIQUE (org_id, client_id, name),
    FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
);

CREATE TABLE brand_assets (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL,
    brand_id   uuid NOT NULL,
    kind       text NOT NULL CHECK (kind IN ('logo', 'watermark', 'font', 'intro', 'outro', 'music', 'image', 'document')),
    name       text NOT NULL,
    object_key text NOT NULL,
    bytes      bigint NOT NULL CHECK (bytes >= 0),
    sha256     bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id),
    FOREIGN KEY (org_id, brand_id) REFERENCES brands (org_id, id) ON DELETE CASCADE
);

CREATE TABLE oauth_credentials (                  -- envelope-encrypted; only the credential service reads it
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    provider       text NOT NULL,
    ciphertext     bytea NOT NULL,
    wrapped_key    bytea NOT NULL,
    kek_id         text NOT NULL,
    scopes         text[] NOT NULL DEFAULT '{}',
    expires_at     timestamptz,
    refreshed_at   timestamptz,
    revoked_at     timestamptz,
    UNIQUE (org_id, id)
);

CREATE TABLE social_accounts (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id              uuid NOT NULL,
    client_id           uuid NOT NULL,
    brand_id            uuid,
    platform            text NOT NULL CHECK (platform IN ('youtube', 'instagram', 'facebook', 'tiktok', 'linkedin', 'x')),
    external_id         text NOT NULL,
    display_name        text NOT NULL,
    credential_id       uuid,
    status              text NOT NULL DEFAULT 'connected' CHECK (status IN ('connected', 'needs_reconnect', 'disconnected')),
    last_checked_at     timestamptz,
    last_error          text,
    UNIQUE (org_id, id), UNIQUE (org_id, client_id, id), UNIQUE (org_id, client_id, platform, external_id),
    FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, client_id, brand_id) REFERENCES brands (org_id, client_id, id) ON DELETE SET NULL (brand_id),
    FOREIGN KEY (org_id, credential_id) REFERENCES oauth_credentials (org_id, id) ON DELETE SET NULL (credential_id)
);

-- ============================================================ campaigns and content
CREATE TABLE campaigns (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL,
    client_id   uuid NOT NULL,
    brand_id    uuid NOT NULL,
    name        text NOT NULL,
    brief       jsonb NOT NULL DEFAULT '{}',      -- objectives, audience, pillars, deliverables, targets
    platforms   text[] NOT NULL DEFAULT '{}',
    starts_on   date,
    ends_on     date,
    budget_minor bigint,
    currency    char(3),
    status      text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'paused', 'completed', 'archived')),
    -- paid-per-view clipping campaigns of the current app (CPM, required tags) keep working as a campaign kind
    kind        text NOT NULL DEFAULT 'content' CHECK (kind IN ('content', 'pay_per_view')),
    pay_terms   jsonb NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on),
    UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
    FOREIGN KEY (org_id, client_id, brand_id) REFERENCES brands (org_id, client_id, id)
);
CREATE INDEX ON campaigns (org_id, client_id, status);

CREATE TABLE content_projects (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL,
    client_id   uuid NOT NULL,
    brand_id    uuid NOT NULL,
    campaign_id uuid,
    name        text NOT NULL,
    stage       text NOT NULL DEFAULT 'brief' CHECK (stage IN
                ('brief', 'intake', 'production', 'internal_review', 'client_review', 'scheduled', 'published', 'archived')),
    owner_membership_id uuid,
    due_at      timestamptz,
    options     jsonb NOT NULL DEFAULT '{}',      -- the current per-job options (formats, clips, captions, ...)
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
    FOREIGN KEY (org_id, client_id, brand_id) REFERENCES brands (org_id, client_id, id),
    FOREIGN KEY (org_id, client_id, campaign_id) REFERENCES campaigns (org_id, client_id, id) ON DELETE SET NULL (campaign_id),
    FOREIGN KEY (org_id, owner_membership_id) REFERENCES memberships (org_id, id) ON DELETE SET NULL (owner_membership_id)
);
CREATE INDEX ON content_projects (org_id, client_id, stage, due_at);

CREATE TABLE source_videos (                      -- today: jobs rows with kind = 'source'
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id       uuid NOT NULL,
    client_id    uuid NOT NULL,
    project_id   uuid NOT NULL,
    origin       text NOT NULL CHECK (origin IN ('upload', 'url', 'live', 'drive')),
    origin_url   text,
    title        text,
    object_key   text,
    sha256       bytea,
    bytes        bigint,
    duration_s   numeric(12, 3),
    width        integer,
    height       integer,
    has_audio    boolean,
    rights       jsonb NOT NULL DEFAULT '{}',
    status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'ready', 'failed', 'expired')),
    engine_meta  jsonb NOT NULL DEFAULT '{}',     -- what the engine keeps in meta today; no product query reads it
    expires_at   timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
    FOREIGN KEY (org_id, client_id, project_id) REFERENCES content_projects (org_id, client_id, id) ON DELETE CASCADE
);
CREATE INDEX ON source_videos (org_id, client_id, created_at DESC);
CREATE INDEX ON source_videos (org_id, client_id, sha256);

CREATE TABLE transcripts (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL,
    source_id  uuid NOT NULL,
    start_s    numeric(12, 3) NOT NULL,
    end_s      numeric(12, 3) NOT NULL,
    language   text,
    model      text NOT NULL,
    words      jsonb NOT NULL,                    -- [{start, end, text}]
    UNIQUE (org_id, id),
    FOREIGN KEY (org_id, source_id) REFERENCES source_videos (org_id, id) ON DELETE CASCADE
);

CREATE TABLE clips (                              -- today: jobs rows with kind = 'clip'
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id             uuid NOT NULL,
    client_id          uuid NOT NULL,
    project_id         uuid NOT NULL,
    source_id          uuid NOT NULL,
    format             text NOT NULL CHECK (format IN ('vertical', 'portrait', 'square', 'landscape')),
    start_s            numeric(12, 3) NOT NULL,
    end_s              numeric(12, 3) NOT NULL,
    scores             jsonb NOT NULL DEFAULT '{}',
    render_status      text NOT NULL DEFAULT 'queued' CHECK (render_status IN ('queued', 'rendering', 'ready', 'failed')),
    review_status      text NOT NULL DEFAULT 'draft' CHECK (review_status IN
                       ('draft', 'internal_review', 'client_review', 'changes_requested', 'approved', 'rejected')),
    current_version_id uuid,
    editor_membership_id uuid,
    due_at             timestamptz,
    engine_meta        jsonb NOT NULL DEFAULT '{}',
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    CHECK (end_s > start_s),
    UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
    FOREIGN KEY (org_id, client_id, project_id) REFERENCES content_projects (org_id, client_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, client_id, source_id) REFERENCES source_videos (org_id, client_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, editor_membership_id) REFERENCES memberships (org_id, id) ON DELETE SET NULL (editor_membership_id)
);
CREATE INDEX ON clips (org_id, client_id, review_status, created_at DESC);
CREATE INDEX ON clips (org_id, project_id);
CREATE INDEX ON clips (org_id, editor_membership_id, due_at);

CREATE TABLE clip_versions (                      -- immutable: every edit makes a new version
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL,
    clip_id       uuid NOT NULL,
    version       integer NOT NULL,
    edit_spec     jsonb NOT NULL,                 -- trim, spans, crop, captions, hook, overlays: input to the renderer
    copy          jsonb NOT NULL DEFAULT '{}',    -- title, description, hashtags per platform
    brand_kit_version integer,
    content_hash  bytea NOT NULL,                 -- sha256 of edit_spec + copy + rendered file; what an approval binds to
    video_key     text,
    preview_key   text,
    cover_key     text,
    duration_s    numeric(12, 3),
    created_by    uuid REFERENCES users ON DELETE SET NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id), UNIQUE (org_id, clip_id, id), UNIQUE (org_id, clip_id, version),
    FOREIGN KEY (org_id, clip_id) REFERENCES clips (org_id, id) ON DELETE CASCADE
);
ALTER TABLE clips ADD FOREIGN KEY (org_id, id, current_version_id)
    REFERENCES clip_versions (org_id, clip_id, id) DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE caption_tracks (                     -- per version and language; burned in or exported as .srt/.vtt
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL,
    version_id uuid NOT NULL,
    language   text NOT NULL,
    cues       jsonb NOT NULL,
    UNIQUE (org_id, version_id, language),
    FOREIGN KEY (org_id, version_id) REFERENCES clip_versions (org_id, id) ON DELETE CASCADE
);

-- ============================================================ jobs
CREATE TABLE processing_jobs (                    -- the database is the truth; Celery only delivers the wake-up
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    client_id       uuid,
    kind            text NOT NULL CHECK (kind IN ('ingest', 'live', 'render', 'compile', 'publish', 'analytics', 'report', 'cleanup')),
    subject_id      uuid NOT NULL,
    status          text NOT NULL DEFAULT 'queued' CHECK (status IN
                    ('queued', 'running', 'succeeded', 'failed', 'dead', 'cancelled')),
    idempotency_key text NOT NULL,
    attempt         integer NOT NULL DEFAULT 0,
    max_attempts    integer NOT NULL DEFAULT 3,
    run_after       timestamptz NOT NULL DEFAULT now(),
    lease_owner     text,
    lease_until     timestamptz,                  -- extended by a heartbeat; an expired lease is re-queued
    cancel_requested boolean NOT NULL DEFAULT false,
    progress        jsonb NOT NULL DEFAULT '{}',
    error_code      text,
    error_detail    text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    finished_at     timestamptz,
    UNIQUE (org_id, id), UNIQUE (org_id, idempotency_key),
    FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
);
CREATE INDEX processing_jobs_due ON processing_jobs (run_after) WHERE status = 'queued';
CREATE INDEX processing_jobs_leases ON processing_jobs (lease_until) WHERE status = 'running';
CREATE INDEX ON processing_jobs (org_id, subject_id);

-- ============================================================ review
CREATE TABLE approval_requests (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL,
    clip_id     uuid NOT NULL,
    version_id  uuid NOT NULL,                    -- the exact version being approved
    stage       text NOT NULL CHECK (stage IN ('internal', 'client')),
    step        smallint NOT NULL DEFAULT 1,      -- multi-level approval
    status      text NOT NULL DEFAULT 'pending' CHECK (status IN
                ('pending', 'approved', 'changes_requested', 'rejected', 'superseded', 'cancelled')),
    requested_by uuid REFERENCES users ON DELETE SET NULL,
    due_at      timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id),
    FOREIGN KEY (org_id, clip_id, version_id) REFERENCES clip_versions (org_id, clip_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX approval_requests_open ON approval_requests (org_id, clip_id, stage, step) WHERE status = 'pending';

CREATE TABLE approval_links (                     -- revocable, expiring link for people without an account
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL,
    client_id   uuid NOT NULL,
    token_hash  bytea NOT NULL UNIQUE,
    reviewer_name  text NOT NULL,
    reviewer_email citext NOT NULL,               -- confirmed with a one-time code before the first decision
    request_ids uuid[] NOT NULL,
    can_decide  boolean NOT NULL DEFAULT true,
    expires_at  timestamptz NOT NULL,
    revoked_at  timestamptz,
    UNIQUE (org_id, id),
    FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
);

CREATE TABLE approval_decisions (                 -- append-only
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id       uuid NOT NULL,
    request_id   uuid NOT NULL,
    decision     text NOT NULL CHECK (decision IN ('approved', 'changes_requested', 'rejected')),
    reason       text,
    content_hash bytea NOT NULL,                  -- copied from the version at decision time
    user_id      uuid REFERENCES users ON DELETE SET NULL,
    link_id      uuid,
    actor_label  text NOT NULL,                   -- name and email as shown then; survives account deletion
    ip           inet,
    decided_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (decision = 'approved' OR reason IS NOT NULL),
    FOREIGN KEY (org_id, request_id) REFERENCES approval_requests (org_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, link_id) REFERENCES approval_links (org_id, id) ON DELETE SET NULL (link_id)
);

CREATE TABLE comments (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL,
    clip_id     uuid NOT NULL,
    version_id  uuid,
    parent_id   uuid,
    visibility  text NOT NULL DEFAULT 'internal' CHECK (visibility IN ('internal', 'client')),
    at_s        numeric(12, 3),                   -- pinned to a moment in the video
    body        text NOT NULL,
    mentions    uuid[] NOT NULL DEFAULT '{}',
    user_id     uuid REFERENCES users ON DELETE SET NULL,
    actor_label text NOT NULL,
    resolved_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id),
    FOREIGN KEY (org_id, clip_id) REFERENCES clips (org_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, clip_id, version_id) REFERENCES clip_versions (org_id, clip_id, id) ON DELETE SET NULL (version_id),
    FOREIGN KEY (org_id, parent_id) REFERENCES comments (org_id, id) ON DELETE CASCADE
);
CREATE INDEX ON comments (org_id, clip_id, created_at);

-- ============================================================ publishing and analytics
CREATE TABLE scheduled_posts (                    -- one row per clip and account; also the publishing job's subject
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL,
    client_id       uuid NOT NULL,
    clip_id         uuid NOT NULL,
    version_id      uuid NOT NULL,
    social_account_id uuid NOT NULL,
    payload         jsonb NOT NULL,               -- validated per platform when created
    publish_at      timestamptz NOT NULL,
    status          text NOT NULL DEFAULT 'scheduled' CHECK (status IN
                    ('scheduled', 'publishing', 'published', 'failed', 'needs_check', 'cancelled')),
    upload_state    jsonb NOT NULL DEFAULT '{}',  -- container/session id, saved before the irreversible call
    last_error      text,
    created_by      uuid REFERENCES users ON DELETE SET NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id), UNIQUE (org_id, version_id, social_account_id),
    FOREIGN KEY (org_id, client_id, clip_id) REFERENCES clips (org_id, client_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, clip_id, version_id) REFERENCES clip_versions (org_id, clip_id, id),
    FOREIGN KEY (org_id, client_id, social_account_id) REFERENCES social_accounts (org_id, client_id, id)
);
CREATE INDEX ON scheduled_posts (org_id, client_id, publish_at);
CREATE INDEX scheduled_posts_due ON scheduled_posts (publish_at) WHERE status = 'scheduled';

CREATE TABLE platform_posts (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id       uuid NOT NULL,
    client_id    uuid NOT NULL,
    scheduled_post_id uuid NOT NULL,
    platform     text NOT NULL,
    external_id  text NOT NULL,
    permalink    text,
    visibility   text,                            -- read back from the platform, never assumed
    published_at timestamptz NOT NULL,
    UNIQUE (org_id, id), UNIQUE (org_id, scheduled_post_id), UNIQUE (org_id, platform, external_id),
    FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
    FOREIGN KEY (org_id, scheduled_post_id) REFERENCES scheduled_posts (org_id, id) ON DELETE CASCADE
);

CREATE TABLE analytics_snapshots (                -- NULL means the platform did not give it; 0 means zero
    org_id        uuid NOT NULL,
    post_id       uuid NOT NULL,
    captured_at   timestamptz NOT NULL,
    views         bigint, likes bigint, comments bigint, shares bigint, saves bigint,
    watch_time_s  numeric, avg_view_pct numeric,
    raw           jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (org_id, post_id, captured_at),
    FOREIGN KEY (org_id, post_id) REFERENCES platform_posts (org_id, id) ON DELETE CASCADE
);

CREATE TABLE learned_models (                     -- today: data/learned.json, one for everybody
    org_id     uuid NOT NULL,
    client_id  uuid NOT NULL,
    model      jsonb NOT NULL,
    sample_size integer NOT NULL,
    trained_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, client_id),
    FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
);

-- ============================================================ AI, billing, notifications, audit
CREATE TABLE ai_configurations (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    task          text NOT NULL,                  -- clip_metadata, rank_moments, ...
    provider      text NOT NULL,                  -- a key of the server-side provider registry, never a URL
    model         text NOT NULL,
    fallback      jsonb NOT NULL DEFAULT '[]',
    credential_id uuid,                           -- bring-your-own key; NULL = platform key
    monthly_budget_minor bigint,
    UNIQUE (org_id, id), UNIQUE (org_id, task),
    FOREIGN KEY (org_id, credential_id) REFERENCES oauth_credentials (org_id, id) ON DELETE SET NULL (credential_id)
);

CREATE TABLE ai_runs (                            -- cost tracking and evaluation
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    job_id         uuid,
    task           text NOT NULL,
    provider       text NOT NULL,
    model          text NOT NULL,
    prompt_version text NOT NULL,
    input_tokens   integer, output_tokens integer, cost_micros bigint, latency_ms integer,
    outcome        text NOT NULL CHECK (outcome IN ('ok', 'invalid_output', 'timeout', 'error', 'fallback')),
    evaluation     jsonb,
    created_at     timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (org_id, job_id) REFERENCES processing_jobs (org_id, id) ON DELETE SET NULL (job_id)
);
CREATE INDEX ON ai_runs (org_id, created_at);

CREATE TABLE billing_customers (
    org_id      uuid PRIMARY KEY REFERENCES organizations ON DELETE CASCADE,
    provider    text NOT NULL,
    external_id text NOT NULL,
    tax         jsonb NOT NULL DEFAULT '{}',      -- GSTIN, billing address
    UNIQUE (provider, external_id)
);

CREATE TABLE subscriptions (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id               uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    plan_id              text NOT NULL REFERENCES plans,
    provider             text NOT NULL,
    external_id          text,
    status               text NOT NULL CHECK (status IN ('trialing', 'active', 'past_due', 'cancelled', 'expired')),
    current_period_start timestamptz NOT NULL,
    current_period_end   timestamptz NOT NULL,
    grace_until          timestamptz,
    entitlement_overrides jsonb NOT NULL DEFAULT '{}',
    UNIQUE (provider, external_id)
);
CREATE UNIQUE INDEX subscriptions_live ON subscriptions (org_id) WHERE status IN ('trialing', 'active', 'past_due');

CREATE TABLE usage_records (                      -- append-only ledger
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    client_id       uuid,
    metric          text NOT NULL CHECK (metric IN
                    ('processing_seconds', 'render_seconds', 'storage_byte_hours', 'ai_cost_micros', 'posts_published')),
    quantity        numeric NOT NULL,
    idempotency_key text NOT NULL,
    occurred_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, idempotency_key)
);
CREATE INDEX ON usage_records (org_id, metric, occurred_at);

CREATE TABLE notifications (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    kind       text NOT NULL,
    payload    jsonb NOT NULL,
    read_at    timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON notifications (org_id, user_id, created_at DESC);

CREATE TABLE audit_events (                       -- append-only: the app role has no UPDATE or DELETE
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id      uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
    client_id   uuid,
    actor_user  uuid,
    actor_label text NOT NULL,
    action      text NOT NULL,                    -- clip.approved, account.connected, member.role_changed, ...
    subject_type text NOT NULL,
    subject_id  text NOT NULL,
    detail      jsonb NOT NULL DEFAULT '{}',      -- never secrets
    ip          inet,
    request_id  text,
    occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON audit_events (org_id, occurred_at DESC);

-- ============================================================ row-level security
CREATE FUNCTION app_org() RETURNS uuid LANGUAGE sql STABLE
    AS $$ SELECT nullif(current_setting('app.org_id', true), '')::uuid $$;
CREATE FUNCTION app_user() RETURNS uuid LANGUAGE sql STABLE
    AS $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;

DO $$
DECLARE t text;
BEGIN
    FOR t IN SELECT c.table_name FROM information_schema.columns c
             JOIN information_schema.tables x USING (table_schema, table_name)
             WHERE c.table_schema = 'public' AND c.column_name = 'org_id' AND x.table_type = 'BASE TABLE'
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY tenant ON %I USING (org_id = app_org()) WITH CHECK (org_id = app_org())', t);
    END LOOP;
END $$;
ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE organizations FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON organizations USING (id = app_org()) WITH CHECK (id = app_org());
-- The workspace switcher: a signed-in user can list their own memberships and those workspaces' names.
CREATE POLICY own_memberships ON memberships FOR SELECT USING (user_id = app_user());
CREATE POLICY own_organizations ON organizations FOR SELECT
    USING (EXISTS (SELECT 1 FROM memberships m WHERE m.org_id = organizations.id AND m.user_id = app_user()));

-- Runtime role: owns nothing, cannot bypass RLS. Migrations run as a different role.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'clipforge_app') THEN
        CREATE ROLE clipforge_app NOLOGIN NOSUPERUSER NOBYPASSRLS;
    END IF;
END $$;
GRANT USAGE ON SCHEMA public TO clipforge_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO clipforge_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO clipforge_app;
REVOKE UPDATE, DELETE ON audit_events, approval_decisions, usage_records, clip_versions FROM clipforge_app;
GRANT UPDATE (video_key, preview_key, cover_key, duration_s, content_hash) ON clip_versions TO clipforge_app;
REVOKE INSERT, UPDATE, DELETE ON plans FROM clipforge_app;
