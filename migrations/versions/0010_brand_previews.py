"""A picture of each brand kit, rendered by a worker."""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def _claim(order: str) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION system_claim_job(who text, lease_seconds integer, OUT org uuid, OUT job uuid,
                                                    OUT token uuid)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock(4207);  -- one at a time, or two workers could both take the last free place
            -- The workspace with the fewest running jobs goes first, so one large customer can't block the others
            UPDATE public.processing_jobs j SET status = 'running', attempt = attempt + 1, worker = who,
                   lease_token = gen_random_uuid(), lease_until = now() + make_interval(secs => lease_seconds),
                   started_at = now(), finished_at = NULL, error = NULL, error_code = NULL
            WHERE j.id = (
                SELECT q.id FROM public.processing_jobs q
                JOIN public.organizations o ON o.id = q.org_id JOIN public.plans p ON p.id = o.plan_id
                CROSS JOIN LATERAL (SELECT count(*) AS n FROM public.processing_jobs r
                                    WHERE r.org_id = q.org_id AND r.status = 'running') busy
                WHERE q.status = 'queued' AND q.run_after <= now()
                  AND busy.n < coalesce((p.limits ->> 'parallel_jobs')::integer, 1000000)
                ORDER BY {order}busy.n, q.run_after, q.created_at
                LIMIT 1 FOR UPDATE OF q SKIP LOCKED)
            RETURNING j.org_id, j.id, j.lease_token INTO org, job, token;
        END $$;
    """


def upgrade() -> None:
    op.execute("""
        ALTER TABLE processing_jobs DROP CONSTRAINT processing_jobs_kind_check,
            ADD CONSTRAINT processing_jobs_kind_check CHECK (kind IN ('ingest', 'render', 'preview'));
        ALTER TABLE brands ADD COLUMN preview_key text, ADD COLUMN preview_version integer;
        DROP TRIGGER unused_files ON brands;
        CREATE TRIGGER unused_files AFTER DELETE OR UPDATE OF logo_key, preview_key ON brands
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('logo_key', 'preview_key');
    """)
    # A preview takes seconds and somebody is looking at the page, so it goes before videos
    op.execute(_claim("(q.kind = 'preview') DESC, "))


def downgrade() -> None:
    op.execute(_claim(""))
    op.execute("""
        DELETE FROM processing_jobs WHERE kind = 'preview';
        ALTER TABLE processing_jobs DROP CONSTRAINT processing_jobs_kind_check,
            ADD CONSTRAINT processing_jobs_kind_check CHECK (kind IN ('ingest', 'render'));
        UPDATE brands SET preview_key = NULL;
        DROP TRIGGER unused_files ON brands;
        CREATE TRIGGER unused_files AFTER DELETE OR UPDATE OF logo_key ON brands
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('logo_key');
        ALTER TABLE brands DROP COLUMN preview_key, DROP COLUMN preview_version;
    """)
