"""What a campaign pays per view, and the words it asks for."""
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE campaigns ADD COLUMN pay jsonb")  # empty: nobody pays per view


def downgrade() -> None:
    op.execute("ALTER TABLE campaigns DROP COLUMN pay")
