"""Invitations to a workspace."""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE invitations (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
            email       citext NOT NULL,
            role_id     uuid NOT NULL,
            client_ids  uuid[] NOT NULL DEFAULT '{}',     -- checked against clients again when accepted
            token_hash  bytea NOT NULL UNIQUE,
            invited_by  uuid REFERENCES users ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            expires_at  timestamptz NOT NULL,
            accepted_at timestamptz,
            revoked_at  timestamptz,
            UNIQUE (org_id, id),
            FOREIGN KEY (org_id, role_id) REFERENCES roles (org_id, id)
        );
        CREATE UNIQUE INDEX invitations_open ON invitations (org_id, email)
            WHERE accepted_at IS NULL AND revoked_at IS NULL;
        SELECT enable_tenant_rls('invitations');
    """)


def downgrade() -> None:
    op.execute("DROP TABLE invitations")
