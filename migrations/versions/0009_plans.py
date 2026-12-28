"""Plans with limits, and the usage ledger. No payment yet."""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

CLAIM = """
        CREATE OR REPLACE FUNCTION system_claim_job(who text, lease_seconds integer, OUT org uuid, OUT job uuid,
                                                    OUT token uuid)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            {lock}
            -- The workspace with the fewest running jobs goes first, so one large customer can't block the others
            UPDATE public.processing_jobs j SET status = 'running', attempt = attempt + 1, worker = who,
                   lease_token = gen_random_uuid(), lease_until = now() + make_interval(secs => lease_seconds),
                   started_at = now(), finished_at = NULL, error = NULL, error_code = NULL
            WHERE j.id = (
                SELECT q.id FROM public.processing_jobs q
                {join}
                CROSS JOIN LATERAL (SELECT count(*) AS n FROM public.processing_jobs r
                                    WHERE r.org_id = q.org_id AND r.status = 'running') busy
                WHERE q.status = 'queued' AND q.run_after <= now() {where}
                ORDER BY busy.n, q.run_after, q.created_at
                LIMIT 1 FOR UPDATE OF q SKIP LOCKED)
            RETURNING j.org_id, j.id, j.lease_token INTO org, job, token;
        END $$;
"""


def upgrade() -> None:
    op.execute("""
        CREATE TABLE plans (
            id     text PRIMARY KEY,
            name   text NOT NULL,
            limits jsonb NOT NULL,                  -- a missing or null limit means "no limit"
            active boolean NOT NULL DEFAULT true
        );
        GRANT SELECT ON plans TO clipforge_app;
        -- Starting values to try out. Prices come with payment (stage 7)
        INSERT INTO plans (id, name, limits) VALUES
            ('preview', 'Preview', '{"clients": 10, "seats": 10, "processing_minutes": 1200, "storage_gb": 200, "parallel_jobs": 2}'),
            ('creator', 'Creator', '{"clients": 2, "seats": 1, "processing_minutes": 300, "storage_gb": 50, "parallel_jobs": 1}'),
            ('starter', 'Agency Starter', '{"clients": 5, "seats": 5, "processing_minutes": 1200, "storage_gb": 200, "parallel_jobs": 2}'),
            ('growth', 'Growth', '{"clients": 20, "seats": 15, "processing_minutes": 4000, "storage_gb": 750, "parallel_jobs": 4}'),
            ('scale', 'Scale', '{"clients": 75, "seats": 50, "processing_minutes": 12000, "storage_gb": 2500, "parallel_jobs": 8}'),
            ('enterprise', 'Enterprise', '{}');

        ALTER TABLE organizations ADD COLUMN plan_id text NOT NULL DEFAULT 'preview' REFERENCES plans;
        -- The app can't give a workspace another plan. scripts/set_plan.py does, with the owner's login
        REVOKE INSERT, UPDATE ON organizations FROM clipforge_app;
        GRANT INSERT (id, name, slug, logo_key, brand_colors, timezone, settings, retention_days, deleted_at),
              UPDATE (name, slug, logo_key, brand_colors, timezone, settings, retention_days, deleted_at)
            ON organizations TO clipforge_app;

        CREATE TABLE usage_records (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id          uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
            client_id       uuid,
            metric          text NOT NULL CHECK (metric IN ('processing_seconds', 'render_seconds')),
            quantity        numeric(14, 3) NOT NULL,
            idempotency_key text NOT NULL,
            occurred_at     timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE (org_id, idempotency_key)
        );
        CREATE INDEX usage_records_metric_idx ON usage_records (org_id, metric, occurred_at);
        SELECT enable_tenant_rls('usage_records');
        REVOKE UPDATE, DELETE ON usage_records FROM clipforge_app;
    """)
    op.execute(CLAIM.format(
        lock="PERFORM pg_advisory_xact_lock(4207);  -- one at a time, or two workers could both take the last free place",
        join="JOIN public.organizations o ON o.id = q.org_id JOIN public.plans p ON p.id = o.plan_id",
        where="AND busy.n < coalesce((p.limits ->> 'parallel_jobs')::integer, 1000000)"))


def downgrade() -> None:
    op.execute(CLAIM.format(lock="", join="", where=""))
    op.execute("""
        DROP TABLE usage_records;
        ALTER TABLE organizations DROP COLUMN plan_id;
        GRANT INSERT, UPDATE ON organizations TO clipforge_app;
        DROP TABLE plans;
    """)
