"""Social accounts of clients, and the connections that are being made."""
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE social_accounts (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id          uuid NOT NULL,
            client_id       uuid NOT NULL,
            brand_id        uuid,
            platform        text NOT NULL CHECK (platform IN ('youtube', 'instagram', 'facebook', 'tiktok')),
            external_id     text NOT NULL,
            display_name    text NOT NULL,
            credential_id   uuid,
            status          text NOT NULL DEFAULT 'connected' CHECK (status IN ('connected', 'needs_reconnect', 'disconnected')),
            expires_at      timestamptz,                  -- by then somebody has to connect it again
            last_error      text,
            last_checked_at timestamptz,
            next_check_at   timestamptz NOT NULL DEFAULT now(),
            warned_at       timestamptz,                  -- that it expires soon
            connected_by    uuid REFERENCES users ON DELETE SET NULL,
            connected_at    timestamptz NOT NULL DEFAULT now(),
            created_at      timestamptz NOT NULL DEFAULT now(),
            CHECK (status <> 'connected' OR credential_id IS NOT NULL),
            UNIQUE (org_id, id), UNIQUE (org_id, client_id, id), UNIQUE (org_id, client_id, platform, external_id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, client_id, brand_id) REFERENCES brands (org_id, client_id, id) ON DELETE SET NULL (brand_id),
            FOREIGN KEY (org_id, credential_id) REFERENCES credentials (org_id, id)
        );
        -- One channel belongs to one client, so that nobody's video can end up on another client's channel
        CREATE UNIQUE INDEX social_accounts_once ON social_accounts (org_id, platform, external_id) WHERE status <> 'disconnected';
        CREATE INDEX social_accounts_check ON social_accounts (next_check_at) WHERE status = 'connected';
        SELECT enable_tenant_rls('social_accounts');

        CREATE TABLE social_connections (                 -- somebody is signing in at a platform right now
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id        uuid NOT NULL,
            client_id     uuid NOT NULL,
            user_id       uuid NOT NULL REFERENCES users ON DELETE CASCADE,
            provider      text NOT NULL CHECK (provider IN ('google', 'meta', 'tiktok')),
            state_hash    bytea NOT NULL UNIQUE,
            verifier      text NOT NULL,                  -- PKCE
            credential_id uuid,                           -- what the platform gave, until the accounts are chosen
            expires_at    timestamptz NOT NULL,
            created_at    timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, credential_id) REFERENCES credentials (org_id, id) ON DELETE SET NULL (credential_id)
        );
        CREATE INDEX ON social_connections (expires_at);
        SELECT enable_tenant_rls('social_connections');

        -- A deleted account or connection leaves no secret behind
        CREATE FUNCTION drop_credential() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM credentials WHERE org_id = OLD.org_id AND id = OLD.credential_id;
            RETURN NULL;
        END $$;
        CREATE TRIGGER drop_credential AFTER DELETE ON social_accounts
            FOR EACH ROW WHEN (OLD.credential_id IS NOT NULL) EXECUTE FUNCTION drop_credential();
        CREATE TRIGGER drop_credential AFTER DELETE ON social_connections
            FOR EACH ROW WHEN (OLD.credential_id IS NOT NULL) EXECUTE FUNCTION drop_credential();

        CREATE POLICY owner_reads ON social_accounts FOR SELECT TO CURRENT_USER USING (true);
        CREATE POLICY owner_reads ON social_connections FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_accounts_to_check() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.social_accounts WHERE status = 'connected' AND next_check_at <= now() $$;
        CREATE FUNCTION system_orgs_with_old_connections() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.social_connections WHERE expires_at <= now() $$;
        REVOKE ALL ON FUNCTION system_orgs_with_accounts_to_check, system_orgs_with_old_connections FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_accounts_to_check, system_orgs_with_old_connections TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION system_orgs_with_accounts_to_check();
        DROP FUNCTION system_orgs_with_old_connections();
        DROP TABLE social_connections, social_accounts;
        DROP FUNCTION drop_credential();
        DELETE FROM credentials WHERE purpose = 'social';
    """)
