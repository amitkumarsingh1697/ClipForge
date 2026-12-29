"""Templates: saved choices for how clips are made."""
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE templates (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations (id) ON DELETE CASCADE,
            client_id   uuid,                             -- null: for all clients of the workspace
            name        text NOT NULL,
            about       text NOT NULL DEFAULT '',
            options     jsonb NOT NULL DEFAULT '{}',      -- as in content_projects.options
            created_at  timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE NULLS NOT DISTINCT (org_id, client_id, name),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
        );
        SELECT enable_tenant_rls('templates');
    """)


def downgrade() -> None:
    op.execute("DROP TABLE templates;")
