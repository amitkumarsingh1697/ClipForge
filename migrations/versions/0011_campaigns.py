"""Campaigns, and who does a clip until when."""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE campaigns (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL,
            client_id   uuid NOT NULL,
            brand_id    uuid NOT NULL,
            name        text NOT NULL,
            brief       jsonb NOT NULL DEFAULT '{}',      -- goal, audience, pillars, notes, targets
            platforms   text[] NOT NULL DEFAULT '{}',
            starts_on   date,
            ends_on     date,
            budget_minor bigint CHECK (budget_minor >= 0),
            currency    text CHECK (currency ~ '^[A-Z]{3}$'),
            status      text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'paused', 'completed', 'archived')),
            owner_membership_id uuid,
            version     integer NOT NULL DEFAULT 1,       -- a change names the version it is based on
            created_at  timestamptz NOT NULL DEFAULT now(),
            CHECK (ends_on >= starts_on),
            CHECK ((budget_minor IS NULL) = (currency IS NULL)),
            UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, client_id, brand_id) REFERENCES brands (org_id, client_id, id)
                DEFERRABLE INITIALLY DEFERRED,
            FOREIGN KEY (org_id, owner_membership_id) REFERENCES memberships (org_id, id)
                ON DELETE SET NULL (owner_membership_id)
        );
        CREATE INDEX ON campaigns (org_id, client_id, status);
        SELECT enable_tenant_rls('campaigns');

        ALTER TABLE content_projects ADD COLUMN campaign_id uuid,
            ADD FOREIGN KEY (org_id, client_id, campaign_id) REFERENCES campaigns (org_id, client_id, id)
                ON DELETE SET NULL (campaign_id);
        CREATE INDEX ON content_projects (org_id, campaign_id);
        CREATE INDEX ON content_projects (org_id, owner_membership_id, due_at);

        ALTER TABLE clips ADD COLUMN editor_membership_id uuid, ADD COLUMN due_at timestamptz,
            ADD FOREIGN KEY (org_id, editor_membership_id) REFERENCES memberships (org_id, id)
                ON DELETE SET NULL (editor_membership_id);
        CREATE INDEX ON clips (org_id, editor_membership_id, due_at);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE clips DROP COLUMN editor_membership_id, DROP COLUMN due_at;
        ALTER TABLE content_projects DROP COLUMN campaign_id;
        DROP INDEX content_projects_org_id_owner_membership_id_due_at_idx;
        DROP TABLE campaigns;
    """)
