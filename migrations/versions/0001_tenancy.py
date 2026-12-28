"""Workspaces, members, clients, brands, projects and the audit log, with row-level security."""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = """
CREATE EXTENSION IF NOT EXISTS citext;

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

CREATE TABLE content_projects (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL,
    client_id   uuid NOT NULL,
    brand_id    uuid NOT NULL,
    name        text NOT NULL,
    stage       text NOT NULL DEFAULT 'brief' CHECK (stage IN
                ('brief', 'intake', 'production', 'internal_review', 'client_review', 'scheduled', 'published', 'archived')),
    owner_membership_id uuid,
    due_at      timestamptz,
    options     jsonb NOT NULL DEFAULT '{}',      -- the current per-job options (formats, clips, captions, ...)
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
    FOREIGN KEY (org_id, client_id, brand_id) REFERENCES brands (org_id, client_id, id),
    FOREIGN KEY (org_id, owner_membership_id) REFERENCES memberships (org_id, id) ON DELETE SET NULL (owner_membership_id)
);
CREATE INDEX ON content_projects (org_id, client_id, stage, due_at);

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
"""

SECURITY = """
CREATE FUNCTION app_org() RETURNS uuid LANGUAGE sql STABLE
    AS $$ SELECT nullif(current_setting('app.org_id', true), '')::uuid $$;
CREATE FUNCTION app_user() RETURNS uuid LANGUAGE sql STABLE
    AS $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;

-- Runtime role: owns nothing, cannot bypass row-level security. The app's login is a member of it.
DO $$ BEGIN
    CREATE ROLE clipforge_app NOLOGIN NOSUPERUSER NOBYPASSRLS;
EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
END $$;
GRANT USAGE ON SCHEMA public TO clipforge_app;

-- Every migration that adds a tenant table calls this.
CREATE FUNCTION enable_tenant_rls(t regclass) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %s USING (org_id = app_org()) WITH CHECK (org_id = app_org())', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %s TO clipforge_app', t);
END $$;
REVOKE ALL ON FUNCTION enable_tenant_rls FROM PUBLIC;

SELECT enable_tenant_rls(t::regclass) FROM unnest(ARRAY['roles', 'memberships', 'clients', 'client_assignments',
    'brands', 'content_projects', 'audit_events']) t;
REVOKE UPDATE, DELETE ON audit_events FROM clipforge_app;

ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE organizations FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON organizations USING (id = app_org()) WITH CHECK (id = app_org());
GRANT SELECT, INSERT, UPDATE, DELETE ON organizations, users TO clipforge_app;

-- The workspace switcher: a signed-in user can list their own memberships and those workspaces' names.
CREATE POLICY own_memberships ON memberships FOR SELECT USING (user_id = app_user());
CREATE POLICY own_organizations ON organizations FOR SELECT
    USING (EXISTS (SELECT 1 FROM memberships m WHERE m.org_id = organizations.id AND m.user_id = app_user()));
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(TABLES)
    op.get_bind().exec_driver_sql(SECURITY.replace("%", "%%"))


def downgrade() -> None:
    # The role stays: it belongs to the whole server, and other databases may use it.
    op.execute("""
        DROP TABLE audit_events, content_projects, brands, client_assignments, clients, memberships, roles,
                   organizations, users;
        DROP FUNCTION enable_tenant_rls(regclass);
        DROP FUNCTION app_org();
        DROP FUNCTION app_user();
        REVOKE USAGE ON SCHEMA public FROM clipforge_app;
    """)
