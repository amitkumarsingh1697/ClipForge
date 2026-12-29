"""Posts: a clip on its way to a social account, and what became of it."""
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE posts (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id          uuid NOT NULL,
            client_id       uuid NOT NULL,
            clip_id         uuid,                         -- empty when the clip was deleted; reports still need the post
            version_id      uuid,                         -- what was chosen, and what was sent
            social_account_id uuid NOT NULL,
            title           text,
            options         jsonb NOT NULL DEFAULT '{}',  -- the platform's own settings, such as who can see it
            publish_at      timestamptz NOT NULL,
            status          text NOT NULL DEFAULT 'scheduled' CHECK (status IN
                            ('scheduled', 'publishing', 'published', 'failed', 'needs_check', 'cancelled')),
            progress        jsonb NOT NULL DEFAULT '{}',  -- the platform's ids, saved before each step that can't be undone
            claim           uuid,                         -- who works on it, and until when they have to say so again
            claimed_until   timestamptz,
            next_try_at     timestamptz,
            started_at      timestamptz,
            last_error      text,
            external_id     text,
            permalink       text,
            visibility      text,                         -- read back from the platform, never assumed
            published_at    timestamptz,
            created_by      uuid REFERENCES users ON DELETE SET NULL,
            created_at      timestamptz NOT NULL DEFAULT now(),
            CHECK (status <> 'published' OR published_at IS NOT NULL),
            CHECK (clip_id IS NOT NULL OR status IN ('published', 'cancelled')),
            UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, client_id, clip_id) REFERENCES clips (org_id, client_id, id) ON DELETE SET NULL (clip_id),
            FOREIGN KEY (org_id, version_id) REFERENCES clip_versions (org_id, id) ON DELETE SET NULL (version_id),
            FOREIGN KEY (org_id, client_id, social_account_id) REFERENCES social_accounts (org_id, client_id, id)
        );
        -- The same clip goes to the same account once
        CREATE UNIQUE INDEX posts_once ON posts (org_id, clip_id, social_account_id) WHERE status <> 'cancelled';
        CREATE INDEX ON posts (org_id, publish_at);
        CREATE INDEX ON posts (org_id, social_account_id);
        CREATE INDEX posts_due ON posts (publish_at) WHERE status IN ('scheduled', 'publishing');
        SELECT enable_tenant_rls('posts');

        -- However a clip is deleted (itself, or with its video), nothing that was planned with it is posted
        CREATE FUNCTION cancel_posts() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE posts SET status = 'cancelled', claim = NULL, last_error = 'The clip was deleted.'
            WHERE org_id = OLD.org_id AND clip_id = OLD.id AND status NOT IN ('published', 'cancelled');
            RETURN OLD;
        END $$;
        CREATE TRIGGER cancel_posts BEFORE DELETE ON clips FOR EACH ROW EXECUTE FUNCTION cancel_posts();

        CREATE POLICY owner_reads ON posts FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_due_posts() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.posts WHERE status = 'scheduled' AND publish_at <= now()
                  OR status = 'publishing' AND coalesce(claimed_until, next_try_at) <= now() $$;
        REVOKE ALL ON FUNCTION system_orgs_with_due_posts FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_due_posts TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION system_orgs_with_due_posts();
        DROP TRIGGER cancel_posts ON clips;
        DROP FUNCTION cancel_posts();
        DROP TABLE posts;
    """)
