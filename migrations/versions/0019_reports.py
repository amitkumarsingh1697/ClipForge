"""Reports for clients, with the numbers that the platforms gave."""
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE analytics_snapshots (                -- NULL means the platform did not give it; 0 means zero
            org_id       uuid NOT NULL,
            post_id      uuid NOT NULL,
            captured_at  timestamptz NOT NULL,
            views        bigint, likes bigint, comments bigint, shares bigint, saves bigint,
            avg_watch_s  double precision,
            PRIMARY KEY (org_id, post_id, captured_at),
            FOREIGN KEY (org_id, post_id) REFERENCES posts (org_id, id) ON DELETE CASCADE
        );
        SELECT enable_tenant_rls('analytics_snapshots');

        CREATE TABLE reports (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id        uuid NOT NULL,
            client_id     uuid NOT NULL,
            brand_id      uuid,                           -- whose look it has
            campaign_id   uuid,                           -- only this campaign
            platform      text CHECK (platform IN ('youtube', 'instagram', 'facebook', 'tiktok')),  -- only this one
            title         text NOT NULL,
            note          text,
            first_day     date NOT NULL,
            last_day      date NOT NULL,
            timezone      text NOT NULL,
            status        text NOT NULL DEFAULT 'collecting' CHECK (status IN ('collecting', 'ready')),
            data          jsonb NOT NULL DEFAULT '{}',    -- frozen, so that a report never changes after it was read
            tries         integer NOT NULL DEFAULT 0,
            claim         uuid,
            next_try_at   timestamptz NOT NULL DEFAULT now(),
            captured_at   timestamptz,                    -- when the platforms were asked
            sent_at       timestamptz,
            created_by    uuid REFERENCES users ON DELETE SET NULL,
            created_at    timestamptz NOT NULL DEFAULT now(),
            CHECK (last_day >= first_day), CHECK (status <> 'ready' OR captured_at IS NOT NULL),
            UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, client_id, brand_id) REFERENCES brands (org_id, client_id, id) ON DELETE SET NULL (brand_id),
            FOREIGN KEY (org_id, client_id, campaign_id) REFERENCES campaigns (org_id, client_id, id) ON DELETE SET NULL (campaign_id)
        );
        CREATE INDEX ON reports (org_id, client_id, created_at DESC);
        CREATE INDEX reports_collecting ON reports (next_try_at) WHERE status = 'collecting';
        SELECT enable_tenant_rls('reports');

        CREATE TABLE report_links (                       -- one for each person it was sent to
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL,
            client_id   uuid NOT NULL,
            report_id   uuid NOT NULL,
            token_hash  bytea NOT NULL UNIQUE,
            name        text NOT NULL,
            email       citext NOT NULL,
            opened_at   timestamptz,
            expires_at  timestamptz NOT NULL,
            revoked_at  timestamptz,
            created_by  uuid REFERENCES users ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id),
            FOREIGN KEY (org_id, client_id, report_id) REFERENCES reports (org_id, client_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON report_links (org_id, report_id);
        SELECT enable_tenant_rls('report_links');

        CREATE POLICY owner_reads ON reports FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_reports_to_fill() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.reports WHERE status = 'collecting' AND next_try_at <= now() $$;
        REVOKE ALL ON FUNCTION system_orgs_with_reports_to_fill FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_reports_to_fill TO clipforge_app;

        CREATE FUNCTION note_unused_agency_logo() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        BEGIN
            IF OLD.logo_key IS DISTINCT FROM NEW.logo_key AND OLD.logo_key IS NOT NULL THEN
                INSERT INTO unused_files (org_id, object_key) VALUES (OLD.id, OLD.logo_key);
            END IF;
            RETURN NULL;
        END $$;
        CREATE TRIGGER unused_files AFTER UPDATE OF logo_key ON organizations
            FOR EACH ROW EXECUTE FUNCTION note_unused_agency_logo();
    """)


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER unused_files ON organizations;
        DROP FUNCTION note_unused_agency_logo();
        DROP FUNCTION system_orgs_with_reports_to_fill();
        DROP TABLE report_links, reports, analytics_snapshots;
    """)
