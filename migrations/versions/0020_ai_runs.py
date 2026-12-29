"""Every request to an AI model, for the monthly budget and the log."""
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE ai_runs (                    -- never what was asked or answered
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            org_id         uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
            client_id      uuid,                  -- no foreign keys: the count outlives a deleted client or job
            job_id         uuid,
            purpose        text NOT NULL,         -- texts, ranking, ...
            prompt_version text NOT NULL,         -- the start of the prompt's hash
            provider       text NOT NULL,
            model          text NOT NULL,
            outcome        text NOT NULL CHECK (outcome IN ('ok', 'invalid_output', 'refused', 'rate_limited',
                                                            'timeout', 'error')),
            input_tokens   integer,
            output_tokens  integer,
            cost_micros    bigint,                -- millionths of a US dollar; NULL when the price is not known
            ms             integer NOT NULL,
            created_at     timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ai_runs_org_id_created_at_idx ON ai_runs (org_id, created_at DESC);
        SELECT enable_tenant_rls('ai_runs');
        REVOKE UPDATE, DELETE ON ai_runs FROM clipforge_app;
    """)


def downgrade() -> None:
    op.execute("DROP TABLE ai_runs")
