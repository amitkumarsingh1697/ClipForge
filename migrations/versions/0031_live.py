"""Live streams: a source video that is watched, and its moments, which are source videos of their own."""
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def _claim(name: str, which: str, limit: str, order: str) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION {name}(who text, lease_seconds integer, OUT org uuid, OUT job uuid, OUT token uuid)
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
                                    WHERE r.org_id = q.org_id AND r.status = 'running' AND r.{which}) busy
                WHERE q.status = 'queued' AND q.run_after <= now() AND q.{which}
                  AND busy.n < {limit}
                ORDER BY {order}busy.n, q.run_after, q.created_at
                LIMIT 1 FOR UPDATE OF q SKIP LOCKED)
            RETURNING j.org_id, j.id, j.lease_token INTO org, job, token;
        END $$;
    """


PARALLEL = "coalesce((p.limits ->> 'parallel_jobs')::integer, 1000000)"
ORDER = "(q.kind IN ('preview', 'write')) DESC, "


def _problems(ours: str) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION system_problems() RETURNS text[]
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
            SELECT array_remove(ARRAY[
                CASE WHEN NOT EXISTS (SELECT 1 FROM heartbeats WHERE kind = 'worker' AND seen_at > now() - interval '3 minutes')
                     THEN 'no_worker' END,
                CASE WHEN NOT EXISTS (SELECT 1 FROM heartbeats WHERE kind = 'courier' AND seen_at > now() - interval '3 minutes')
                     THEN 'no_courier' END,
                -- A customer who waits for their own other videos is no problem of ours
                CASE WHEN (SELECT is_on FROM switches WHERE id = 'processing') AND EXISTS (
                        SELECT 1 FROM processing_jobs q WHERE status = 'queued' AND run_after < now() - interval '30 minutes'{ours}
                        AND NOT EXISTS (SELECT 1 FROM processing_jobs r WHERE r.org_id = q.org_id AND r.status = 'running'{ours})
                        AND EXISTS (SELECT 1 FROM organizations o JOIN plans p ON p.id = o.plan_id
                                    WHERE o.id = q.org_id AND coalesce((p.limits ->> 'parallel_jobs')::integer, 1) > 0))
                     THEN 'videos_wait' END,
                CASE WHEN (SELECT is_on FROM switches WHERE id = 'publishing') AND EXISTS (
                        SELECT 1 FROM posts WHERE status = 'scheduled' AND publish_at < now() - interval '15 minutes')
                     THEN 'posts_late' END], NULL)
        $$;
    """


def upgrade() -> None:
    op.execute("""
        ALTER TABLE source_videos ADD COLUMN live_id uuid,   -- a moment of this stream
            ADD CONSTRAINT source_videos_live_fkey FOREIGN KEY (org_id, project_id, live_id)
                REFERENCES source_videos (org_id, project_id, id) ON DELETE CASCADE;
        CREATE INDEX source_videos_live_idx ON source_videos (org_id, live_id) WHERE live_id IS NOT NULL;
        ALTER TABLE processing_jobs DROP CONSTRAINT processing_jobs_kind_check,
            ADD CONSTRAINT processing_jobs_kind_check CHECK (kind IN ('ingest', 'render', 'preview', 'write', 'live'));
        ALTER TABLE heartbeats DROP CONSTRAINT heartbeats_kind_check,
            ADD CONSTRAINT heartbeats_kind_check CHECK (kind IN ('worker', 'courier', 'live'));
    """)
    # A stream is watched for hours with little work, so it has workers of its own and takes no place from the videos
    op.execute(_claim("system_claim_job", "kind <> 'live'", PARALLEL, ORDER))
    op.execute(_claim("system_claim_live_job", "kind = 'live'", f"least(2, {PARALLEL})", ""))
    op.execute("""
        REVOKE ALL ON FUNCTION system_claim_live_job FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_claim_live_job TO clipforge_app;
    """)
    op.execute(_problems(" AND kind <> 'live'"))


def downgrade() -> None:
    op.execute(_problems(""))
    op.execute("DROP FUNCTION system_claim_live_job(text, integer)")
    op.execute("DELETE FROM processing_jobs WHERE kind = 'live'")
    op.execute(_claim("system_claim_job", "kind IS NOT NULL", PARALLEL, ORDER))
    op.execute("""
        DELETE FROM source_videos WHERE live_id IS NOT NULL;
        ALTER TABLE source_videos DROP COLUMN live_id;
        ALTER TABLE processing_jobs DROP CONSTRAINT processing_jobs_kind_check,
            ADD CONSTRAINT processing_jobs_kind_check CHECK (kind IN ('ingest', 'render', 'preview', 'write'));
        DELETE FROM heartbeats WHERE kind = 'live';
        ALTER TABLE heartbeats DROP CONSTRAINT heartbeats_kind_check,
            ADD CONSTRAINT heartbeats_kind_check CHECK (kind IN ('worker', 'courier'));
    """)
