"""Jobs, and the finished versions of a clip."""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE processing_jobs (              -- the only place that knows what is queued and who works on it
            id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id           uuid NOT NULL,
            client_id        uuid NOT NULL,
            kind             text NOT NULL CHECK (kind IN ('ingest', 'render')),
            subject_id       uuid NOT NULL,         -- the source video or the clip
            status           text NOT NULL DEFAULT 'queued' CHECK (status IN
                             ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
            idempotency_key  text NOT NULL,
            attempt          integer NOT NULL DEFAULT 0,
            max_attempts     integer NOT NULL DEFAULT 3,
            run_after        timestamptz NOT NULL DEFAULT now(),
            lease_token      uuid,                  -- changes with every attempt: an old worker can't write any more
            lease_until      timestamptz,
            worker           text,
            cancel_requested boolean NOT NULL DEFAULT false,
            error_code       text,
            error            text,
            created_at       timestamptz NOT NULL DEFAULT now(),
            started_at       timestamptz,
            finished_at      timestamptz,
            UNIQUE (org_id, id), UNIQUE (org_id, idempotency_key),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE
        );
        CREATE INDEX processing_jobs_due ON processing_jobs (run_after) WHERE status = 'queued';
        CREATE INDEX processing_jobs_running ON processing_jobs (org_id, lease_until) WHERE status = 'running';
        CREATE INDEX processing_jobs_subject ON processing_jobs (org_id, subject_id);
        SELECT enable_tenant_rls('processing_jobs');

        CREATE TABLE clip_versions (                -- never changed: every edit makes a new one
            id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id            uuid NOT NULL,
            clip_id           uuid NOT NULL,
            version           integer NOT NULL,
            edit_spec         jsonb NOT NULL,       -- what the renderer was asked for
            copy              jsonb NOT NULL DEFAULT '{}',  -- title, descriptions and hashtags per platform
            brand_kit_version integer,
            content_hash      bytea NOT NULL,       -- sha256 of edit_spec, copy and the file; what an approval is for
            video_key         text NOT NULL,
            cover_key         text,
            bytes             bigint NOT NULL,
            duration_s        double precision NOT NULL,
            width             integer NOT NULL,
            height            integer NOT NULL,
            created_by        uuid REFERENCES users ON DELETE SET NULL,
            created_at        timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE (org_id, clip_id, id), UNIQUE (org_id, clip_id, version),
            FOREIGN KEY (org_id, clip_id) REFERENCES clips (org_id, id) ON DELETE CASCADE
        );
        SELECT enable_tenant_rls('clip_versions');
        REVOKE UPDATE ON clip_versions FROM clipforge_app;

        ALTER TABLE clips ADD COLUMN current_version_id uuid;
        ALTER TABLE clips ADD CONSTRAINT clips_current_version_fkey FOREIGN KEY (org_id, id, current_version_id)
            REFERENCES clip_versions (org_id, clip_id, id) ON DELETE SET NULL (current_version_id)
            DEFERRABLE INITIALLY DEFERRED;

        -- Workers serve every workspace. These functions are all they can do outside of one: take the next job, and
        -- learn which workspaces have work whose worker disappeared.
        CREATE POLICY owner_works ON processing_jobs TO CURRENT_USER USING (true) WITH CHECK (true);
        CREATE FUNCTION system_claim_job(who text, lease_seconds integer, OUT org uuid, OUT job uuid, OUT token uuid)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            -- The workspace with the fewest running jobs goes first, so one large customer can't block the others
            UPDATE public.processing_jobs j SET status = 'running', attempt = attempt + 1, worker = who,
                   lease_token = gen_random_uuid(), lease_until = now() + make_interval(secs => lease_seconds),
                   started_at = now(), finished_at = NULL, error = NULL, error_code = NULL
            WHERE j.id = (
                SELECT q.id FROM public.processing_jobs q WHERE q.status = 'queued' AND q.run_after <= now()
                ORDER BY (SELECT count(*) FROM public.processing_jobs r
                          WHERE r.org_id = q.org_id AND r.status = 'running'), q.run_after, q.created_at
                LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING j.org_id, j.id, j.lease_token INTO org, job, token;
        END $$;
        CREATE FUNCTION system_orgs_with_lost_jobs() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.processing_jobs WHERE status = 'running' AND lease_until < now() $$;
        REVOKE ALL ON FUNCTION system_claim_job, system_orgs_with_lost_jobs FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_claim_job, system_orgs_with_lost_jobs TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE clips DROP CONSTRAINT clips_current_version_fkey;
        ALTER TABLE clips DROP COLUMN current_version_id;
        DROP FUNCTION system_claim_job(text, integer);
        DROP FUNCTION system_orgs_with_lost_jobs();
        DROP TABLE clip_versions, processing_jobs;
    """)
