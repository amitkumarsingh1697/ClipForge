"""A brand's own font for its captions."""
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE brands ADD COLUMN font_key text, ADD COLUMN font_name text, ADD COLUMN font_scale double precision;
        DROP TRIGGER unused_files ON brands;
        CREATE TRIGGER unused_files AFTER DELETE OR UPDATE OF logo_key, preview_key, font_key ON brands
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('logo_key', 'preview_key', 'font_key');
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE brands SET font_key = NULL;
        DROP TRIGGER unused_files ON brands;
        CREATE TRIGGER unused_files AFTER DELETE OR UPDATE OF logo_key, preview_key ON brands
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('logo_key', 'preview_key');
        ALTER TABLE brands DROP COLUMN font_key, DROP COLUMN font_name, DROP COLUMN font_scale;
    """)
