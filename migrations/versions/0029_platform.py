"""The area of the people who run ClipForge: what they see, their few switches, and a log of what they did."""
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

READS = ("invoices", "ai_runs", "usage_records", "clip_versions", "memberships", "roles", "clients", "processing_jobs")

USERS = "id, email, name, password_hash, email_verified_at, google_sub, trial_used_at, terms_version, terms_accepted_at, created_at, updated_at"
SESSIONS = "id, user_id, token_hash, ip, user_agent, created_at, last_seen_at, expires_at, revoked_at"


def upgrade() -> None:
    for t in READS:  # the functions below run as the owner of the tables, and forced row security applies to it too
        op.execute(f"""DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = '{t}' AND policyname = 'owner_reads') THEN
                CREATE POLICY owner_reads ON {t} FOR SELECT TO CURRENT_USER USING (true);
            END IF; END $$""")
    op.execute(f"""
        ALTER TABLE users DROP COLUMN totp_secret_enc;  -- was never used
        CREATE TABLE admin_keys (                    -- the authenticator app of an administrator. scripts/make_admin.py
            user_id     uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
            ciphertext  bytea NOT NULL,
            wrapped_key bytea NOT NULL,
            kek_id      text NOT NULL,
            last_step   bigint NOT NULL DEFAULT 0     -- a code works once
        );
        GRANT SELECT, UPDATE (wrapped_key, kek_id) ON admin_keys TO clipforge_app;
        ALTER TABLE sessions ADD COLUMN admin_until timestamptz;
        -- The app can't make an administrator, open the admin area without a new code, or let a person back in
        REVOKE INSERT, UPDATE ON users, sessions FROM clipforge_app;
        GRANT INSERT ({USERS}), UPDATE ({USERS}) ON users TO clipforge_app;
        GRANT INSERT ({SESSIONS}), UPDATE ({SESSIONS}) ON sessions TO clipforge_app;

        CREATE TABLE admin_events (                  -- append-only, also for the administrators
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            admin       uuid,                        -- no foreign key: it outlives the account
            admin_email text NOT NULL,
            action      text NOT NULL,
            subject     text NOT NULL DEFAULT '',
            occurred_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE switches (
            id         text PRIMARY KEY,
            is_on      boolean NOT NULL DEFAULT true,
            changed_at timestamptz
        );
        INSERT INTO switches (id) VALUES ('registration'), ('processing'), ('publishing');
        GRANT SELECT ON switches TO clipforge_app;
        CREATE TABLE heartbeats (                    -- the workers and couriers that run
            name       text PRIMARY KEY,
            kind       text NOT NULL CHECK (kind IN ('worker', 'courier')),
            started_at timestamptz NOT NULL DEFAULT now(),
            seen_at    timestamptz NOT NULL DEFAULT now()
        );
        GRANT SELECT, INSERT, UPDATE, DELETE ON heartbeats TO clipforge_app;

        -- ------------------------------------------------------------ who may
        CREATE FUNCTION admin_open(session uuid, step bigint) RETURNS timestamptz
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE who users; until timestamptz;
        BEGIN
            SELECT u.* INTO who FROM sessions s JOIN users u ON u.id = s.user_id
                WHERE s.id = session AND s.revoked_at IS NULL AND s.expires_at > now() AND u.is_platform_admin AND u.disabled_at IS NULL;
            IF NOT FOUND THEN RETURN NULL; END IF;
            UPDATE admin_keys SET last_step = step WHERE user_id = who.id AND last_step < step;
            IF NOT FOUND THEN RETURN NULL; END IF;
            UPDATE sessions SET admin_until = now() + interval '2 hours' WHERE id = session RETURNING admin_until INTO until;
            INSERT INTO admin_events (admin, admin_email, action) VALUES (who.id, who.email, 'opened');
            RETURN until;
        END $$;
        -- Every function below asks this first
        CREATE FUNCTION admin_check(session uuid) RETURNS users
            LANGUAGE plpgsql STABLE SET search_path = pg_catalog, public AS $$
        DECLARE who users;
        BEGIN
            SELECT u.* INTO who FROM sessions s JOIN users u ON u.id = s.user_id
                WHERE s.id = session AND s.revoked_at IS NULL AND s.expires_at > now() AND s.admin_until > now()
                  AND u.is_platform_admin AND u.disabled_at IS NULL;
            IF NOT FOUND THEN RAISE insufficient_privilege USING MESSAGE = 'not an open administrator session'; END IF;
            RETURN who;
        END $$;

        -- ------------------------------------------------------------ what they see: numbers and accounts, never content
        CREATE FUNCTION admin_storage(o uuid) RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
            SELECT (coalesce((SELECT sum(bytes) FROM uploads WHERE org_id = o AND status <> 'used'), 0)
                  + coalesce((SELECT sum(bytes) FROM source_videos WHERE org_id = o AND object_key IS NOT NULL), 0)
                  + coalesce((SELECT sum(b) FROM (SELECT max(bytes) AS b FROM clip_versions WHERE org_id = o GROUP BY video_key) f), 0))::bigint
        $$;

        CREATE FUNCTION admin_overview(session uuid) RETURNS jsonb
            LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            PERFORM admin_check(session);
            RETURN jsonb_build_object(
                'workspaces', (SELECT count(*) FROM organizations WHERE deleted_at IS NULL),
                'new_workspaces', (SELECT count(*) FROM organizations WHERE deleted_at IS NULL AND created_at > now() - interval '7 days'),
                'people', (SELECT count(*) FROM users WHERE email_verified_at IS NOT NULL),
                'active_people', (SELECT count(DISTINCT user_id) FROM sessions WHERE last_seen_at > now() - interval '7 days'),
                'storage_bytes', (SELECT coalesce(sum(admin_storage(id)), 0) FROM organizations),
                'processed_minutes', (SELECT coalesce(sum(quantity), 0) / 60 FROM usage_records
                                      WHERE metric = 'processing_seconds' AND occurred_at > now() - interval '30 days'),
                'plans', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', p.name, 'workspaces', n) ORDER BY p.position, p.name), '[]')
                          FROM (SELECT plan_id, count(*) AS n FROM organizations WHERE deleted_at IS NULL GROUP BY 1) x JOIN plans p ON p.id = plan_id),
                'monthly', (SELECT coalesce(sum(total), 0) FROM subscriptions WHERE status = 'active' AND cancel IS NULL AND cancelled_at IS NULL),
                'queue', (SELECT jsonb_build_object('waiting', count(*) FILTER (WHERE status = 'queued'),
                                 'running', count(*) FILTER (WHERE status = 'running'),
                                 'oldest', min(run_after) FILTER (WHERE status = 'queued' AND run_after <= now()))
                          FROM processing_jobs WHERE status IN ('queued', 'running')),
                'jobs', (SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY kind), '[]') FROM (
                    SELECT kind, count(*) FILTER (WHERE status = 'succeeded') AS ok, count(*) FILTER (WHERE status = 'failed') AS failed
                    FROM processing_jobs WHERE finished_at > now() - interval '24 hours' GROUP BY kind) x),
                'posts', (SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY name), '[]') FROM (
                    SELECT a.platform AS name, count(*) FILTER (WHERE p.status = 'published') AS ok,
                           count(*) FILTER (WHERE p.status IN ('failed', 'needs_check')) AS failed
                    FROM posts p JOIN social_accounts a ON a.id = p.social_account_id
                    WHERE p.status IN ('published', 'failed', 'needs_check') AND p.started_at > now() - interval '7 days' GROUP BY 1) x),
                'late_posts', (SELECT count(*) FROM posts WHERE status = 'scheduled' AND publish_at < now() - interval '10 minutes'),
                'accounts', (SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY name), '[]') FROM (
                    SELECT platform AS name, count(*) FILTER (WHERE status = 'connected') AS ok,
                           count(*) FILTER (WHERE status = 'needs_reconnect') AS failed
                    FROM social_accounts WHERE status <> 'disconnected' GROUP BY 1) x),
                'ai', (SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY name), '[]') FROM (
                    SELECT provider AS name, count(*) FILTER (WHERE outcome = 'ok') AS ok, count(*) FILTER (WHERE outcome <> 'ok') AS failed,
                           round(avg(ms))::int AS ms
                    FROM ai_runs WHERE created_at > now() - interval '24 hours' GROUP BY 1) x),
                'processes', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', name, 'kind', kind, 'started_at', started_at,
                                     'seen_at', seen_at, 'alive', seen_at > now() - interval '2 minutes') ORDER BY kind, name), '[]') FROM heartbeats),
                'switches', (SELECT jsonb_agg(jsonb_build_object('id', id, 'is_on', is_on, 'changed_at', changed_at) ORDER BY id) FROM switches),
                'database', current_setting('server_version'), 'database_bytes', pg_database_size(current_database()));
        END $$;

        CREATE FUNCTION admin_workspaces(session uuid, q text, skip integer) RETURNS jsonb
            LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            PERFORM admin_check(session);
            RETURN (SELECT coalesce(jsonb_agg(jsonb_build_object('id', o.id, 'name', o.name, 'plan', p.name, 'created_at', o.created_at,
                'deleted_at', o.deleted_at,
                'owners', (SELECT coalesce(jsonb_agg(u.email ORDER BY u.email), '[]') FROM memberships m JOIN roles r ON r.id = m.role_id
                           JOIN users u ON u.id = m.user_id WHERE m.org_id = o.id AND r.key = 'owner' AND m.status = 'active'),
                'people', (SELECT count(*) FROM memberships WHERE org_id = o.id AND status = 'active'),
                'clients', (SELECT count(*) FROM clients WHERE org_id = o.id AND status <> 'archived'),
                'minutes', (SELECT coalesce(sum(quantity), 0) / 60 FROM usage_records WHERE org_id = o.id AND metric = 'processing_seconds'
                            AND occurred_at >= timezone(o.timezone, date_trunc('month', timezone(o.timezone, now())))),
                'storage_bytes', admin_storage(o.id),
                'paid', (SELECT coalesce(sum(total), 0) FROM invoices WHERE org_id = o.id),
                'failed_jobs', (SELECT count(*) FROM processing_jobs WHERE org_id = o.id AND status = 'failed' AND finished_at > now() - interval '7 days')
                ) ORDER BY o.created_at DESC, o.id), '[]')
              FROM (SELECT * FROM organizations x WHERE q = '' OR strpos(lower(x.name), lower(q)) > 0 OR x.id::text = q
                        OR EXISTS (SELECT 1 FROM memberships m JOIN users u ON u.id = m.user_id WHERE m.org_id = x.id AND lower(u.email::text) = lower(q))
                    ORDER BY created_at DESC, id OFFSET skip LIMIT 51) o JOIN plans p ON p.id = o.plan_id);
        END $$;

        CREATE FUNCTION admin_people(session uuid, q text, skip integer) RETURNS jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE who users := admin_check(session);
        BEGIN
            IF q <> '' THEN
                INSERT INTO admin_events (admin, admin_email, action, subject) VALUES (who.id, who.email, 'searched_people', q);
            END IF;
            RETURN (SELECT coalesce(jsonb_agg(jsonb_build_object('id', u.id, 'email', u.email, 'name', u.name, 'created_at', u.created_at,
                'confirmed', u.email_verified_at IS NOT NULL, 'blocked_at', u.disabled_at, 'is_admin', u.is_platform_admin,
                'seen_at', (SELECT max(last_seen_at) FROM sessions WHERE user_id = u.id),
                'workspaces', (SELECT coalesce(jsonb_agg(o.name ORDER BY o.name), '[]') FROM memberships m JOIN organizations o ON o.id = m.org_id
                               WHERE m.user_id = u.id AND m.status = 'active' AND o.deleted_at IS NULL)) ORDER BY u.created_at DESC, u.id), '[]')
              FROM (SELECT * FROM users x WHERE q = '' OR strpos(lower(x.email::text), lower(q)) > 0 OR strpos(lower(x.name), lower(q)) > 0
                    ORDER BY created_at DESC, id OFFSET skip LIMIT 51) u);
        END $$;

        CREATE FUNCTION admin_payments(session uuid, skip integer) RETURNS jsonb
            LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            PERFORM admin_check(session);
            RETURN jsonb_build_object(
                'subscriptions', (SELECT coalesce(jsonb_agg(jsonb_build_object('id', s.id, 'workspace', o.name, 'plan', p.name,
                        'provider', s.provider, 'external_id', s.external_id, 'status', s.status, 'total', s.total, 'current_end', s.current_end,
                        'past_due_since', s.past_due_since, 'cancelled_at', s.cancelled_at, 'cancel', s.cancel, 'created_at', s.created_at,
                        'refund', s.refund) ORDER BY s.refund DESC, s.past_due_since IS NULL, s.created_at DESC, s.id), '[]')
                    FROM (SELECT x.*, EXISTS (SELECT 1 FROM invoices i WHERE i.subscription_id = x.id AND i.paid_at > x.cancelled_at) AS refund
                          FROM subscriptions x WHERE x.status <> 'expired' AND (x.status <> 'created' OR x.created_at > now() - interval '2 days')
                          ORDER BY refund DESC, x.past_due_since IS NULL, x.created_at DESC, x.id OFFSET skip LIMIT 51) s
                    JOIN organizations o ON o.id = s.org_id JOIN plans p ON p.id = s.plan_id),
                'events', (SELECT coalesce(jsonb_agg(jsonb_build_object('id', e.event_id, 'provider', e.provider, 'kind', e.kind, 'external_id', e.external_id,
                        'workspace', o.name, 'received_at', e.received_at) ORDER BY e.received_at DESC, e.event_id), '[]')
                    FROM (SELECT * FROM payment_events ORDER BY received_at DESC, event_id LIMIT 50) e LEFT JOIN organizations o ON o.id = e.workspace));
        END $$;

        -- The message is left out: it can hold the name of a video
        CREATE FUNCTION admin_jobs(session uuid, skip integer) RETURNS jsonb
            LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            PERFORM admin_check(session);
            RETURN (SELECT coalesce(jsonb_agg(jsonb_build_object('id', j.id, 'workspace', o.name, 'kind', j.kind, 'status', j.status,
                'error_code', j.error_code, 'attempt', j.attempt, 'worker', j.worker, 'created_at', j.created_at, 'finished_at', j.finished_at)
                ORDER BY j.status = 'failed', j.created_at DESC, j.id), '[]')
              FROM (SELECT * FROM processing_jobs WHERE status IN ('queued', 'running') OR status = 'failed' AND finished_at > now() - interval '30 days'
                    ORDER BY status = 'failed', created_at DESC, id OFFSET skip LIMIT 51) j JOIN organizations o ON o.id = j.org_id);
        END $$;

        CREATE FUNCTION admin_log(session uuid, skip integer) RETURNS jsonb
            LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            PERFORM admin_check(session);
            RETURN (SELECT coalesce(jsonb_agg(jsonb_build_object('id', id, 'admin', admin_email, 'action', action, 'subject', subject,
                'occurred_at', occurred_at) ORDER BY id DESC), '[]') FROM (SELECT * FROM admin_events ORDER BY id DESC OFFSET skip LIMIT 51) e);
        END $$;

        -- ------------------------------------------------------------ what they can do
        CREATE FUNCTION admin_block(session uuid, person uuid, block boolean) RETURNS boolean
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE who users := admin_check(session); them users;
        BEGIN
            UPDATE users SET disabled_at = CASE WHEN block THEN coalesce(disabled_at, now()) END
                WHERE id = person AND NOT is_platform_admin RETURNING * INTO them;
            IF NOT FOUND THEN RETURN false; END IF;
            IF block THEN UPDATE sessions SET revoked_at = now() WHERE user_id = person AND revoked_at IS NULL; END IF;
            INSERT INTO admin_events (admin, admin_email, action, subject)
                VALUES (who.id, who.email, CASE WHEN block THEN 'blocked' ELSE 'unblocked' END, them.email);
            RETURN true;
        END $$;
        CREATE FUNCTION admin_switch(session uuid, which text, wanted boolean) RETURNS boolean
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE who users := admin_check(session);
        BEGIN
            UPDATE switches SET is_on = wanted, changed_at = now() WHERE id = which AND is_on <> wanted;
            IF FOUND THEN
                INSERT INTO admin_events (admin, admin_email, action, subject)
                    VALUES (who.id, who.email, CASE WHEN wanted THEN 'switched_on' ELSE 'switched_off' END, which);
            END IF;
            RETURN EXISTS (SELECT 1 FROM switches WHERE id = which);
        END $$;

        REVOKE ALL ON FUNCTION admin_open, admin_check, admin_storage, admin_overview, admin_workspaces, admin_people, admin_payments,
            admin_jobs, admin_log, admin_block, admin_switch FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION admin_open, admin_overview, admin_workspaces, admin_people, admin_payments, admin_jobs, admin_log,
            admin_block, admin_switch TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION admin_switch(uuid, text, boolean), admin_block(uuid, uuid, boolean), admin_log(uuid, integer), admin_jobs(uuid, integer),
            admin_payments(uuid, integer), admin_people(uuid, text, integer), admin_workspaces(uuid, text, integer), admin_overview(uuid),
            admin_storage(uuid), admin_check(uuid), admin_open(uuid, bigint);
        DROP TABLE heartbeats, switches, admin_events, admin_keys;
        ALTER TABLE sessions DROP COLUMN admin_until;
        ALTER TABLE users ADD COLUMN totp_secret_enc bytea;
        GRANT INSERT, UPDATE ON users, sessions TO clipforge_app;
    """)
    for t in READS:
        op.execute(f"DROP POLICY IF EXISTS owner_reads ON {t}")
