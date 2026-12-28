"""Client portal: links for people without an account, and what they decide and write."""
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE approval_links (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL,
            client_id   uuid NOT NULL,
            token_hash  bytea NOT NULL UNIQUE,
            reviewer_name  text NOT NULL,
            reviewer_email citext NOT NULL,               -- confirmed with a code before the first decision
            request_ids uuid[] NOT NULL,
            note        text,
            code_hash   bytea,
            code_until  timestamptz,
            proof_hashes bytea[] NOT NULL DEFAULT '{}',   -- the browsers in which a code was entered
            opened_at   timestamptz,
            expires_at  timestamptz NOT NULL,
            revoked_at  timestamptz,
            created_by  uuid REFERENCES users ON DELETE SET NULL,
            created_label text NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON approval_links (org_id, client_id, created_at);
        CREATE INDEX approval_links_requests ON approval_links USING gin (request_ids);
        SELECT enable_tenant_rls('approval_links');

        ALTER TABLE approval_decisions ADD COLUMN link_id uuid, ADD COLUMN on_behalf_of text,
            ADD CONSTRAINT approval_decisions_recorded_check CHECK (on_behalf_of IS NULL OR reason IS NOT NULL),
            ADD FOREIGN KEY (org_id, link_id) REFERENCES approval_links (org_id, id) ON DELETE SET NULL (link_id);
        ALTER TABLE comments ADD COLUMN link_id uuid,
            ADD FOREIGN KEY (org_id, link_id) REFERENCES approval_links (org_id, id) ON DELETE SET NULL (link_id);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE approval_decisions DROP COLUMN link_id, DROP COLUMN on_behalf_of;
        ALTER TABLE comments DROP COLUMN link_id;
        DROP TABLE approval_links;
    """)
