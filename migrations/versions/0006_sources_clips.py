"""Source videos and clips."""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE source_videos (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id        uuid NOT NULL,
            client_id     uuid NOT NULL,
            project_id    uuid NOT NULL,
            origin        text NOT NULL CHECK (origin IN ('upload', 'url', 'live', 'drive')),
            origin_name   text,                    -- the file name or address it came from
            title         text,
            object_key    text,                    -- in storage
            bytes         bigint,
            duration_s    double precision,
            width         integer,
            height        integer,
            status        text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'ready', 'failed', 'expired')),
            error         text,
            engine_status text NOT NULL DEFAULT 'queued',  -- the engine's own finer status
            engine_files  jsonb NOT NULL DEFAULT '{}',     -- paths in the running job's folder; meaningless afterwards
            engine_meta   jsonb NOT NULL DEFAULT '{}',     -- the engine's notes and progress; no product query reads it
            created_by    uuid REFERENCES users ON DELETE SET NULL,
            created_at    timestamptz NOT NULL DEFAULT now(),
            updated_at    timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE (org_id, client_id, id), UNIQUE (org_id, project_id, id),
            FOREIGN KEY (org_id, client_id, project_id) REFERENCES content_projects (org_id, client_id, id) ON DELETE CASCADE
        );
        CREATE INDEX source_videos_client_idx ON source_videos (org_id, client_id, created_at DESC);
        SELECT enable_tenant_rls('source_videos');

        CREATE TABLE clips (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id        uuid NOT NULL,
            client_id     uuid NOT NULL,
            project_id    uuid NOT NULL,
            source_id     uuid NOT NULL,
            title         text,
            format        text NOT NULL CHECK (format IN ('vertical', 'portrait', 'square', 'landscape')),
            start_s       double precision NOT NULL,       -- in the source; a compilation has the range of its parts
            end_s         double precision NOT NULL,
            score         double precision,
            render_status text NOT NULL DEFAULT 'queued' CHECK (render_status IN ('queued', 'rendering', 'ready', 'failed')),
            review_status text NOT NULL DEFAULT 'draft' CHECK (review_status IN
                          ('draft', 'internal_review', 'client_review', 'changes_requested', 'approved', 'rejected')),
            error         text,
            engine_status text NOT NULL DEFAULT 'queued',
            engine_files  jsonb NOT NULL DEFAULT '{}',
            engine_meta   jsonb NOT NULL DEFAULT '{}',
            created_at    timestamptz NOT NULL DEFAULT now(),
            updated_at    timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
            FOREIGN KEY (org_id, client_id, project_id) REFERENCES content_projects (org_id, client_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, project_id, source_id) REFERENCES source_videos (org_id, project_id, id) ON DELETE CASCADE
        );
        CREATE INDEX clips_client_idx ON clips (org_id, client_id, review_status, created_at DESC);
        CREATE INDEX clips_source_idx ON clips (org_id, source_id);
        CREATE INDEX clips_project_idx ON clips (org_id, project_id);
        SELECT enable_tenant_rls('clips');
    """)


def downgrade() -> None:
    op.execute("DROP TABLE clips, source_videos")
