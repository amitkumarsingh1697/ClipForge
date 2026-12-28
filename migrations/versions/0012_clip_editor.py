"""The piece of the original video that the clip editor plays, and a strip of pictures of it."""
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE clips ADD COLUMN work_key text, ADD COLUMN strip_key text,
            ADD COLUMN work_start_s double precision, ADD COLUMN work_end_s double precision,
            ADD CHECK (num_nulls(work_key, strip_key, work_start_s, work_end_s) IN (0, 4)),
            ADD CHECK (work_end_s > work_start_s);
        CREATE TRIGGER unused_files AFTER DELETE OR UPDATE OF work_key, strip_key ON clips
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('work_key', 'strip_key');
    """)


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER unused_files ON clips;
        ALTER TABLE clips DROP COLUMN work_key, DROP COLUMN strip_key, DROP COLUMN work_start_s, DROP COLUMN work_end_s;
    """)
