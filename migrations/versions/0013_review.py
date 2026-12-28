"""Reviews: who asked for which version, what was decided, and comments on a version."""
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

STAGES = "'brief', 'intake', 'production', 'internal_review', 'client_review', {}'scheduled', 'published', 'archived'"
REVIEW = "'draft', 'internal_review', {}'client_review', 'changes_requested', 'approved', 'rejected'"


def _checks(stage: str, review: str) -> str:
    return f"""
        ALTER TABLE content_projects DROP CONSTRAINT content_projects_stage_check,
            ADD CONSTRAINT content_projects_stage_check CHECK (stage IN ({STAGES.format(stage)}));
        ALTER TABLE clips DROP CONSTRAINT clips_review_status_check,
            ADD CONSTRAINT clips_review_status_check CHECK (review_status IN ({REVIEW.format(review)}));
    """


def upgrade() -> None:
    op.execute(_checks("'approved', ", "'internal_approved', "))
    op.execute("""
        CREATE TABLE approval_requests (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL,
            client_id   uuid NOT NULL,
            clip_id     uuid NOT NULL,
            version_id  uuid NOT NULL,                    -- the exact version being approved
            stage       text NOT NULL CHECK (stage IN ('internal', 'client')),
            step        smallint NOT NULL DEFAULT 1,      -- several people one after the other
            status      text NOT NULL DEFAULT 'pending' CHECK (status IN
                        ('pending', 'approved', 'changes_requested', 'rejected', 'superseded', 'cancelled')),
            note        text,
            requested_by uuid REFERENCES users ON DELETE SET NULL,
            requested_label text NOT NULL,
            due_at      timestamptz,
            created_at  timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id),
            FOREIGN KEY (org_id, client_id, clip_id) REFERENCES clips (org_id, client_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, clip_id, version_id) REFERENCES clip_versions (org_id, clip_id, id) ON DELETE CASCADE
        );
        CREATE UNIQUE INDEX approval_requests_open ON approval_requests (org_id, clip_id, stage, step) WHERE status = 'pending';
        CREATE INDEX approval_requests_queue ON approval_requests (org_id, status, created_at);
        SELECT enable_tenant_rls('approval_requests');

        CREATE TABLE approval_decisions (                 -- append-only
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL,
            request_id   uuid NOT NULL,
            decision     text NOT NULL CHECK (decision IN ('approved', 'changes_requested', 'rejected')),
            reason       text,
            content_hash bytea NOT NULL,                  -- of the version at decision time
            user_id      uuid REFERENCES users ON DELETE SET NULL,
            actor_label  text NOT NULL,                   -- name and email as shown then; survives account deletion
            ip           inet,
            decided_at   timestamptz NOT NULL DEFAULT now(),
            CHECK (decision = 'approved' OR reason IS NOT NULL),
            UNIQUE (org_id, id),
            FOREIGN KEY (org_id, request_id) REFERENCES approval_requests (org_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON approval_decisions (org_id, request_id);
        SELECT enable_tenant_rls('approval_decisions');
        REVOKE UPDATE, DELETE ON approval_decisions FROM clipforge_app;

        CREATE TABLE comments (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL,
            client_id   uuid NOT NULL,
            clip_id     uuid NOT NULL,
            version_id  uuid NOT NULL,                    -- the one it is about
            parent_id   uuid,
            visibility  text NOT NULL DEFAULT 'internal' CHECK (visibility IN ('internal', 'client')),
            at_s        double precision CHECK (at_s >= 0),   -- a moment in the finished video
            body        text NOT NULL,
            mentions    uuid[] NOT NULL DEFAULT '{}',     -- memberships
            user_id     uuid REFERENCES users ON DELETE SET NULL,
            actor_label text NOT NULL,
            resolved_at timestamptz,
            created_at  timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE (org_id, clip_id, id),
            FOREIGN KEY (org_id, client_id, clip_id) REFERENCES clips (org_id, client_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, clip_id, version_id) REFERENCES clip_versions (org_id, clip_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, clip_id, parent_id) REFERENCES comments (org_id, clip_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON comments (org_id, clip_id, created_at);
        SELECT enable_tenant_rls('comments');
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE comments, approval_decisions, approval_requests;
        UPDATE content_projects SET stage = 'client_review' WHERE stage = 'approved';
        UPDATE clips SET review_status = 'internal_review' WHERE review_status = 'internal_approved';
    """)
    op.execute(_checks("", ""))
