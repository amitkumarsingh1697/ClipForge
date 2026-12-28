"""Sign-in sessions, one-time links and rate limits. All global: they exist before a workspace is chosen."""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE sessions (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id      uuid NOT NULL REFERENCES users ON DELETE CASCADE,
            token_hash   bytea NOT NULL UNIQUE,   -- sha256 of the cookie value; the value itself is never stored
            ip           inet,
            user_agent   text,
            created_at   timestamptz NOT NULL DEFAULT now(),
            last_seen_at timestamptz NOT NULL DEFAULT now(),
            expires_at   timestamptz NOT NULL,
            revoked_at   timestamptz
        );
        CREATE INDEX sessions_user_id_idx ON sessions (user_id) WHERE revoked_at IS NULL;

        CREATE TABLE user_tokens (                -- email verification and password reset, single use
            id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
            purpose    text NOT NULL CHECK (purpose IN ('verify_email', 'reset_password')),
            token_hash bytea NOT NULL UNIQUE,
            expires_at timestamptz NOT NULL,
            used_at    timestamptz
        );
        CREATE INDEX user_tokens_user_id_idx ON user_tokens (user_id);

        CREATE TABLE rate_limits (
            key        text PRIMARY KEY,          -- what is limited, plus a hash of the email or address
            count      integer NOT NULL,
            expires_at timestamptz NOT NULL
        );
        CREATE INDEX ix_rate_limits_expires_at ON rate_limits (expires_at);

        GRANT SELECT, INSERT, UPDATE, DELETE ON sessions, user_tokens, rate_limits TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE rate_limits, user_tokens, sessions")
