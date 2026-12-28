"""Notifications: what each member is told, in the app and by email."""
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE memberships ADD COLUMN notice_choices jsonb NOT NULL DEFAULT '{}';  -- only what differs from the default

        CREATE TABLE notifications (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id        uuid NOT NULL,
            client_id     uuid NOT NULL,
            clip_id       uuid,
            membership_id uuid NOT NULL,
            event_key     text NOT NULL,                  -- one event reaches a person once
            kind          text NOT NULL,
            text          text NOT NULL,
            excerpt       text,                           -- of a comment, a note or a reason
            path          text NOT NULL,                  -- of the page, inside the workspace
            in_app        boolean NOT NULL,
            read_at       timestamptz,
            email_status  text CHECK (email_status IN ('due', 'sending', 'sent', 'skipped', 'failed', 'unknown')),
            email_after   timestamptz,
            email_attempts smallint NOT NULL DEFAULT 0,
            created_at    timestamptz NOT NULL DEFAULT now(),
            CHECK (email_status IS NULL OR email_after IS NOT NULL),
            UNIQUE (org_id, membership_id, event_key),
            FOREIGN KEY (org_id, membership_id) REFERENCES memberships (org_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE,
            FOREIGN KEY (org_id, client_id, clip_id) REFERENCES clips (org_id, client_id, id) ON DELETE CASCADE
        );
        CREATE INDEX notifications_list ON notifications (org_id, membership_id, created_at DESC) WHERE in_app;
        CREATE INDEX notifications_event ON notifications (org_id, event_key);
        CREATE INDEX notifications_clip ON notifications (org_id, clip_id);
        CREATE INDEX notifications_mail ON notifications (email_after) WHERE email_status IN ('due', 'sending');
        CREATE INDEX notifications_age ON notifications (created_at);
        SELECT enable_tenant_rls('notifications');

        CREATE POLICY owner_reads ON notifications FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_due_emails() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.notifications
                  WHERE email_status IN ('due', 'sending') AND email_after <= now() $$;
        CREATE FUNCTION system_orgs_with_old_notices(days integer) RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.notifications WHERE created_at < now() - make_interval(days => days) $$;
        REVOKE ALL ON FUNCTION system_orgs_with_due_emails, system_orgs_with_old_notices FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_due_emails, system_orgs_with_old_notices TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION system_orgs_with_due_emails();
        DROP FUNCTION system_orgs_with_old_notices(integer);
        DROP TABLE notifications;
        ALTER TABLE memberships DROP COLUMN notice_choices;
    """)
