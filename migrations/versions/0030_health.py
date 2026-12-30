"""What an uptime service may know: whether the work gets done. No numbers and no names."""
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION system_problems() RETURNS text[]
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
            SELECT array_remove(ARRAY[
                CASE WHEN NOT EXISTS (SELECT 1 FROM heartbeats WHERE kind = 'worker' AND seen_at > now() - interval '3 minutes')
                     THEN 'no_worker' END,
                CASE WHEN NOT EXISTS (SELECT 1 FROM heartbeats WHERE kind = 'courier' AND seen_at > now() - interval '3 minutes')
                     THEN 'no_courier' END,
                -- A customer who waits for their own other videos is no problem of ours
                CASE WHEN (SELECT is_on FROM switches WHERE id = 'processing') AND EXISTS (
                        SELECT 1 FROM processing_jobs q WHERE status = 'queued' AND run_after < now() - interval '30 minutes'
                        AND NOT EXISTS (SELECT 1 FROM processing_jobs r WHERE r.org_id = q.org_id AND r.status = 'running')
                        AND EXISTS (SELECT 1 FROM organizations o JOIN plans p ON p.id = o.plan_id
                                    WHERE o.id = q.org_id AND coalesce((p.limits ->> 'parallel_jobs')::integer, 1) > 0))
                     THEN 'videos_wait' END,
                CASE WHEN (SELECT is_on FROM switches WHERE id = 'publishing') AND EXISTS (
                        SELECT 1 FROM posts WHERE status = 'scheduled' AND publish_at < now() - interval '15 minutes')
                     THEN 'posts_late' END], NULL)
        $$;
        REVOKE ALL ON FUNCTION system_problems FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_problems TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION system_problems()")
