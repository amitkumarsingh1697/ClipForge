"""People's own pictures for the cover of a clip."""
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE clip_pictures (  -- they stay as long as the clip, because its older versions may show them
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL,
            clip_id     uuid NOT NULL,
            object_key  text NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (org_id, clip_id) REFERENCES clips (org_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON clip_pictures (org_id, clip_id);
        SELECT enable_tenant_rls('clip_pictures');
        CREATE TRIGGER unused_files AFTER DELETE ON clip_pictures
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('object_key');
    """)


def downgrade() -> None:
    op.execute("DROP TABLE clip_pictures")
