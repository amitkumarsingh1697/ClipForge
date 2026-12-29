"""Reports that make themselves every week or month, and their emails."""
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE report_schedules (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL,
            client_id    uuid NOT NULL,
            brand_id     uuid,
            campaign_id  uuid,
            platform     text CHECK (platform IN ('youtube', 'instagram', 'facebook', 'tiktok')),
            every        text NOT NULL CHECK (every IN ('week', 'month')),
            title        text NOT NULL,
            note         text,
            send         boolean NOT NULL DEFAULT false,  -- false: a person reads it first
            recipients   jsonb NOT NULL DEFAULT '[]',     -- [{name, email}]
            active       boolean NOT NULL DEFAULT true,
            next_at      timestamptz NOT NULL,
            created_by   uuid REFERENCES users ON DELETE SET NULL,
            created_at   timestamptz NOT NULL DEFAULT now(),
            CHECK (NOT send OR jsonb_array_length(recipients) > 0),
            UNIQUE (org_id, id), UNIQUE (org_id, client_id, id),
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, client_id, brand_id) REFERENCES brands (org_id, client_id, id) ON DELETE SET NULL (brand_id),
            -- without its campaign, it would suddenly be about everything
            FOREIGN KEY (org_id, client_id, campaign_id) REFERENCES campaigns (org_id, client_id, id) ON DELETE CASCADE
        );
        CREATE INDEX report_schedules_due ON report_schedules (next_at) WHERE active;
        CREATE INDEX ON report_schedules (org_id, client_id);
        SELECT enable_tenant_rls('report_schedules');

        ALTER TABLE reports ADD COLUMN schedule_id uuid,
            ADD FOREIGN KEY (org_id, client_id, schedule_id) REFERENCES report_schedules (org_id, client_id, id)
                ON DELETE SET NULL (schedule_id);
        CREATE UNIQUE INDEX reports_once ON reports (org_id, schedule_id, first_day);

        -- Empty: a person sent this link, and the email left with the request
        ALTER TABLE report_links ADD COLUMN mail text CHECK (mail IN ('due', 'sending', 'sent', 'failed', 'unknown')),
            ADD COLUMN mail_at timestamptz, ADD COLUMN mail_tries integer NOT NULL DEFAULT 0;
        CREATE INDEX report_links_mail_due ON report_links (mail_at) WHERE mail IN ('due', 'sending');

        CREATE POLICY owner_reads ON report_schedules FOR SELECT TO CURRENT_USER USING (true);
        CREATE POLICY owner_reads ON report_links FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_report_schedules_due() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.report_schedules WHERE active AND next_at <= now() $$;
        CREATE FUNCTION system_orgs_with_report_mails_due() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.report_links WHERE mail IN ('due', 'sending') AND mail_at <= now() $$;
        REVOKE ALL ON FUNCTION system_orgs_with_report_schedules_due, system_orgs_with_report_mails_due FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_report_schedules_due, system_orgs_with_report_mails_due TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION system_orgs_with_report_schedules_due();
        DROP FUNCTION system_orgs_with_report_mails_due();
        DROP POLICY owner_reads ON report_links;
        ALTER TABLE report_links DROP COLUMN mail, DROP COLUMN mail_at, DROP COLUMN mail_tries;
        ALTER TABLE reports DROP COLUMN schedule_id;
        DROP TABLE report_schedules;
    """)
