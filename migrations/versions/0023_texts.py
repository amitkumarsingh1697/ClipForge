"""Texts made from a clip: posts for other channels, quote cards, and ideas for its hook and title."""
from alembic import op

revision = "0023"
down_revision = "0022"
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
        CREATE TABLE texts (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL,
            client_id   uuid NOT NULL,
            clip_id     uuid NOT NULL,
            kind        text NOT NULL CHECK (kind IN ('linkedin', 'x', 'newsletter', 'blog_outline', 'quote_card', 'ideas')),
            status      text NOT NULL CHECK (status IN ('writing', 'ready', 'failed')),
            by_ai       boolean NOT NULL,                 -- the AI writes it. False: only its picture is made
            title       text NOT NULL DEFAULT '',         -- on a quote card: who said it
            body        text NOT NULL DEFAULT '',
            data        jsonb NOT NULL DEFAULT '{}',      -- the ideas
            picture_key text,                             -- of a quote card
            error       text,
            version     integer NOT NULL DEFAULT 1,       -- a change names the version it is based on
            approved_by text,                             -- a name; any change takes the approval back
            approved_at timestamptz,
            created_by  uuid REFERENCES users (id) ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            updated_at  timestamptz NOT NULL DEFAULT now(),
            CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
            UNIQUE (org_id, id),
            FOREIGN KEY (org_id, client_id, clip_id) REFERENCES clips (org_id, client_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON texts (org_id, clip_id, created_at);
        SELECT enable_tenant_rls('texts');
        CREATE TRIGGER unused_files AFTER DELETE OR UPDATE OF picture_key ON texts
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('picture_key');
        ALTER TABLE processing_jobs DROP CONSTRAINT processing_jobs_kind_check,
            ADD CONSTRAINT processing_jobs_kind_check CHECK (kind IN ('ingest', 'render', 'preview', 'write'));
    """)
    # Like a preview, a text takes seconds and somebody waits for it
    op.execute(_claim("(q.kind IN ('preview', 'write')) DESC, "))


def downgrade() -> None:
    op.execute(_claim("(q.kind = 'preview') DESC, "))
    op.execute("""
        DELETE FROM processing_jobs WHERE kind = 'write';
        ALTER TABLE processing_jobs DROP CONSTRAINT processing_jobs_kind_check,
            ADD CONSTRAINT processing_jobs_kind_check CHECK (kind IN ('ingest', 'render', 'preview'));
        DELETE FROM texts;
        DROP TABLE texts;
    """)
