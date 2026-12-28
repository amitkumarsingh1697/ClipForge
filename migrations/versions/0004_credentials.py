"""Encrypted credentials, and the first function that works across workspaces."""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE credentials (                -- envelope-encrypted; only app/modules/credentials reads it
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
            purpose     text NOT NULL CHECK (purpose IN ('ai', 'social')),
            provider    text NOT NULL,
            hint        text NOT NULL DEFAULT '', -- the last characters, so people can tell keys apart
            ciphertext  bytea NOT NULL,
            wrapped_key bytea NOT NULL,           -- the row's own key, encrypted with the master key kek_id
            kek_id      text NOT NULL,
            created_by  uuid REFERENCES users ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id)
        );
        CREATE UNIQUE INDEX credentials_one_ai_key ON credentials (org_id, provider) WHERE purpose = 'ai';
        SELECT enable_tenant_rls('credentials');

        -- Key rotation has to find rows in every workspace. The app's login still can't: it may only call this function,
        -- which returns workspace ids and nothing else. The policy is for the owner of the tables, who runs the function.
        CREATE POLICY owner_reads ON credentials FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_old_keys(current_kek text) RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.credentials WHERE kek_id <> current_kek $$;
        REVOKE ALL ON FUNCTION system_orgs_with_old_keys FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_old_keys TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION system_orgs_with_old_keys(text); DROP TABLE credentials")
