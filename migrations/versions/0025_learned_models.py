"""What was learned from a client's own posts."""
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE learned_models (
            org_id       uuid NOT NULL,
            client_id    uuid NOT NULL,
            model        jsonb NOT NULL,
            sample_size  integer NOT NULL,                -- clips that counted
            trained_at   timestamptz NOT NULL,
            PRIMARY KEY (org_id, client_id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
        );
        SELECT enable_tenant_rls('learned_models');
        CREATE POLICY owner_reads ON learned_models FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_clients_to_learn() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT n.org_id FROM public.post_numbers n
                  LEFT JOIN public.learned_models m ON m.org_id = n.org_id AND m.client_id = n.client_id
                  WHERE n.captured_at IS NOT NULL AND (m.trained_at IS NULL OR m.trained_at <= now() - interval '1 day') $$;
        REVOKE ALL ON FUNCTION system_orgs_with_clients_to_learn FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_clients_to_learn TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION system_orgs_with_clients_to_learn();
        DROP TABLE learned_models;
    """)
