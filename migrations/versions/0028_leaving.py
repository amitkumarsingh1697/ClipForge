"""Downloading everything, deleting a workspace or an account, and which terms a person agreed to."""
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users ADD COLUMN terms_version text, ADD COLUMN terms_accepted_at timestamptz;

        CREATE TABLE workspace_exports (             -- a ZIP with everything, made by the courier
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
            requested_by uuid REFERENCES users ON DELETE SET NULL,
            status       text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'running', 'ready', 'failed')),
            files_done   integer NOT NULL DEFAULT 0,
            files_total  integer,
            object_key   text,
            bytes        bigint,
            tries        integer NOT NULL DEFAULT 0,
            claim        uuid,
            next_try_at  timestamptz NOT NULL DEFAULT now(),  -- while it runs: when its courier counts as dead
            created_at   timestamptz NOT NULL DEFAULT now(),
            expires_at   timestamptz,                -- the file is deleted then
            UNIQUE (org_id, id)
        );
        SELECT enable_tenant_rls('workspace_exports');
        CREATE UNIQUE INDEX one_export_at_a_time ON workspace_exports (org_id) WHERE status IN ('waiting', 'running');
        CREATE TRIGGER unused_files AFTER DELETE ON workspace_exports
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('object_key');
        CREATE POLICY owner_reads ON workspace_exports FOR SELECT TO CURRENT_USER USING (true);

        -- What the law wants kept when a workspace is gone. The app can't read or change these
        CREATE TABLE kept_invoices (
            number    text PRIMARY KEY,
            workspace uuid NOT NULL,
            paid_at   timestamptz NOT NULL,
            invoice   jsonb NOT NULL,
            kept_at   timestamptz NOT NULL DEFAULT now()
        );
        -- After a backup is brought back, these have to be deleted again
        CREATE TABLE erased_workspaces (
            workspace  uuid PRIMARY KEY,
            deleted_at timestamptz NOT NULL,
            erased_at  timestamptz NOT NULL DEFAULT now()
        );

        CREATE FUNCTION system_orgs_with_exports() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM workspace_exports
                  WHERE status IN ('waiting', 'running') AND next_try_at <= now() OR expires_at <= now() $$;

        CREATE FUNCTION system_orgs_to_erase() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT id FROM organizations WHERE deleted_at <= now() - interval '30 days' $$;

        -- The end of a workspace. It checks the 30 days itself, so that no mistake in the app can shorten them.
        -- Files, subscriptions and permissions at the platforms are dealt with before.
        CREATE FUNCTION system_orgs_erase(target uuid) RETURNS uuid
            LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE since timestamptz;
        BEGIN
            PERFORM set_config('app.org_id', target::text, true);
            SELECT deleted_at INTO since FROM organizations
                WHERE id = target AND deleted_at <= now() - interval '30 days' FOR UPDATE;
            IF NOT FOUND THEN RETURN NULL; END IF;
            INSERT INTO kept_invoices (number, workspace, paid_at, invoice)
                SELECT i.number, i.org_id, i.paid_at, to_jsonb(i) FROM invoices i WHERE i.org_id = target;
            INSERT INTO erased_workspaces (workspace, deleted_at) VALUES (target, since);
            DELETE FROM organizations WHERE id = target;
            DELETE FROM unused_files WHERE org_id = target;  -- the storage was emptied before
            RETURN target;
        END $$;

        REVOKE ALL ON FUNCTION system_orgs_with_exports, system_orgs_to_erase, system_orgs_erase FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_exports, system_orgs_to_erase, system_orgs_erase TO clipforge_app;
        REVOKE DELETE ON organizations FROM clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        GRANT DELETE ON organizations TO clipforge_app;
        DROP FUNCTION system_orgs_erase(uuid);
        DROP FUNCTION system_orgs_to_erase();
        DROP FUNCTION system_orgs_with_exports();
        DROP TABLE workspace_exports, kept_invoices, erased_workspaces;
        ALTER TABLE users DROP COLUMN terms_version, DROP COLUMN terms_accepted_at;
    """)
