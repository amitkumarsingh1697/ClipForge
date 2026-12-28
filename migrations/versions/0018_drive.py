"""Google Drive: whose Drive may be opened, and videos that come from there."""
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE credentials DROP CONSTRAINT credentials_purpose_check,
            ADD CONSTRAINT credentials_purpose_check CHECK (purpose IN ('ai', 'social', 'drive'));

        CREATE TABLE drive_logins (                       -- one for each person in a workspace
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id        uuid NOT NULL,
            user_id       uuid NOT NULL,
            email         text,                           -- of the Google account
            credential_id uuid,                           -- empty: not signed in, or not any more
            state_hash    bytea UNIQUE,                   -- a sign-in that is under way
            verifier      text,                           -- PKCE
            project_id    uuid,                           -- where the videos of that sign-in go
            state_until   timestamptz,
            created_at    timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE (org_id, user_id),
            CHECK (num_nulls(state_hash, verifier, state_until) IN (0, 3)),
            FOREIGN KEY (org_id, user_id) REFERENCES memberships (org_id, user_id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, project_id) REFERENCES content_projects (org_id, id) ON DELETE SET NULL (project_id),
            FOREIGN KEY (org_id, credential_id) REFERENCES credentials (org_id, id)
        );
        SELECT enable_tenant_rls('drive_logins');
        CREATE TRIGGER drop_credential AFTER DELETE ON drive_logins
            FOR EACH ROW WHEN (OLD.credential_id IS NOT NULL) EXECUTE FUNCTION drop_credential();

        ALTER TABLE source_videos ADD COLUMN drive_file_id text,
            ADD CONSTRAINT source_videos_drive_check CHECK (origin <> 'drive' OR drive_file_id IS NOT NULL);
        CREATE UNIQUE INDEX source_videos_drive_once ON source_videos (org_id, project_id, drive_file_id);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE source_videos DROP COLUMN drive_file_id;
        DROP TABLE drive_logins;
        DELETE FROM credentials WHERE purpose = 'drive';
        ALTER TABLE credentials DROP CONSTRAINT credentials_purpose_check,
            ADD CONSTRAINT credentials_purpose_check CHECK (purpose IN ('ai', 'social'));
    """)
