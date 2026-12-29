"""How each post is doing now, and when its platform is asked again."""
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE analytics_snapshots ADD COLUMN avg_view_pct double precision;
        -- What the clip was like when it went out: later edits, or deleting it, must not change what is learned
        ALTER TABLE posts ADD COLUMN traits jsonb NOT NULL DEFAULT '{}';

        CREATE TABLE post_numbers (                       -- one row for each published post
            org_id       uuid NOT NULL,
            post_id      uuid NOT NULL,
            client_id    uuid NOT NULL,
            social_account_id uuid NOT NULL,
            next_at      timestamptz DEFAULT now(),       -- NULL: not asked any more
            asked_at     timestamptz,
            missing      text,                            -- why the last question gave no numbers
            captured_at  timestamptz,                     -- when the numbers below were given; NULL means never
            views        bigint, likes bigint, comments bigint, shares bigint, saves bigint,
            avg_watch_s  double precision, avg_view_pct double precision,
            PRIMARY KEY (org_id, post_id),
            FOREIGN KEY (org_id, client_id, post_id) REFERENCES posts (org_id, client_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, client_id, social_account_id) REFERENCES social_accounts (org_id, client_id, id)
        );
        CREATE INDEX post_numbers_next_at_idx ON post_numbers (next_at);
        CREATE INDEX post_numbers_captured_at_idx ON post_numbers (captured_at);
        CREATE INDEX post_numbers_org_id_social_account_id_idx ON post_numbers (org_id, social_account_id);
        INSERT INTO post_numbers (org_id, post_id, client_id, social_account_id)
            SELECT org_id, id, client_id, social_account_id FROM posts WHERE status = 'published';
        SELECT enable_tenant_rls('post_numbers');
        CREATE INDEX ON posts (org_id, client_id, published_at);

        -- However a post gets published, its numbers are asked for from then on. A platform needs a while to have some
        CREATE FUNCTION watch_post() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        BEGIN
            INSERT INTO post_numbers (org_id, post_id, client_id, social_account_id, next_at)
            VALUES (NEW.org_id, NEW.id, NEW.client_id, NEW.social_account_id, now() + interval '1 hour') ON CONFLICT DO NOTHING;
            RETURN NULL;
        END $$;
        CREATE TRIGGER watch_post AFTER UPDATE OF status ON posts FOR EACH ROW
            WHEN (NEW.status = 'published' AND OLD.status <> 'published') EXECUTE FUNCTION watch_post();

        CREATE POLICY owner_reads ON post_numbers FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_numbers_to_ask() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.post_numbers WHERE next_at <= now() $$;
        CREATE FUNCTION system_orgs_with_old_numbers(days integer) RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.post_numbers WHERE captured_at <= now() - make_interval(days => days) $$;
        REVOKE ALL ON FUNCTION system_orgs_with_numbers_to_ask, system_orgs_with_old_numbers FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_numbers_to_ask, system_orgs_with_old_numbers TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION system_orgs_with_numbers_to_ask();
        DROP FUNCTION system_orgs_with_old_numbers(integer);
        DROP TRIGGER watch_post ON posts;
        DROP FUNCTION watch_post();
        DROP INDEX posts_org_id_client_id_published_at_idx;
        DROP TABLE post_numbers;
        ALTER TABLE posts DROP COLUMN traits;
        ALTER TABLE analytics_snapshots DROP COLUMN avg_view_pct;
    """)
