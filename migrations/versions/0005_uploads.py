"""Uploads that go straight from the browser to storage."""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE uploads (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL,
            client_id    uuid NOT NULL,
            name         text NOT NULL,           -- the person's file name, only ever shown
            object_key   text NOT NULL UNIQUE,    -- made by the server
            storage_id   text NOT NULL,           -- the multipart upload in storage
            bytes        bigint NOT NULL CHECK (bytes > 0),
            part_bytes   bigint NOT NULL CHECK (part_bytes > 0),
            status       text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'complete')),
            created_by   uuid REFERENCES users ON DELETE SET NULL,
            created_at   timestamptz NOT NULL DEFAULT now(),
            expires_at   timestamptz NOT NULL,    -- when an unfinished upload is thrown away
            completed_at timestamptz,
            UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
        );
        CREATE INDEX uploads_open_idx ON uploads (expires_at) WHERE status = 'open';
        SELECT enable_tenant_rls('uploads');

        CREATE POLICY owner_reads ON uploads FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_expired_uploads() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.uploads WHERE status = 'open' AND expires_at < now() $$;
        REVOKE ALL ON FUNCTION system_orgs_with_expired_uploads FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_expired_uploads TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION system_orgs_with_expired_uploads(); DROP TABLE uploads")
