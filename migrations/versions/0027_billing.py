"""Subscriptions, invoices and trials."""
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        -- A month's price before tax, in paise. Empty: this plan can't be bought
        ALTER TABLE plans ADD COLUMN price integer CHECK (price > 0), ADD COLUMN position integer NOT NULL DEFAULT 0;
        UPDATE plans SET price = 99900, position = 1 WHERE id = 'creator';
        UPDATE plans SET price = 499900, position = 2 WHERE id = 'starter';
        -- With 18% GST this stays under 15,000 rupees, above which every renewal needs the customer's one-time code
        UPDATE plans SET price = 1199900, position = 3 WHERE id = 'growth';
        UPDATE plans SET price = 2499900, position = 4 WHERE id = 'scale';
        INSERT INTO plans (id, name, limits) VALUES
            ('trial', 'Free trial', '{"clients": 5, "seats": 5, "processing_minutes": 300, "storage_gb": 50, "parallel_jobs": 1}'),
            -- Nothing is deleted, and nothing can be added
            ('paused', 'Paused', '{"closed": true, "clients": 0, "seats": 0, "processing_minutes": 0, "storage_gb": 0, "parallel_jobs": 0}');

        ALTER TABLE users ADD COLUMN trial_used_at timestamptz;  -- one free trial per person

        CREATE TABLE billing_accounts (
            org_id        uuid PRIMARY KEY REFERENCES organizations ON DELETE CASCADE,
            trial_ends_at timestamptz,
            fixed_plan    text REFERENCES plans,   -- given by hand, wins over everything. scripts/set_plan.py
            reminded_at   timestamptz,             -- that the trial ends soon
            buyer         jsonb                    -- who the invoices are for
        );
        INSERT INTO billing_accounts (org_id, fixed_plan) SELECT id, plan_id FROM organizations WHERE plan_id <> 'preview';
        SELECT enable_tenant_rls('billing_accounts');
        REVOKE INSERT, UPDATE, DELETE ON billing_accounts FROM clipforge_app;
        GRANT INSERT (org_id, trial_ends_at, buyer), UPDATE (reminded_at, buyer) ON billing_accounts TO clipforge_app;

        CREATE TABLE subscriptions (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id         uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
            plan_id        text NOT NULL REFERENCES plans,
            provider       text NOT NULL,
            external_id    text NOT NULL,
            pay_url        text NOT NULL,           -- the provider's page to pay, or to change the card
            total          integer NOT NULL CHECK (total > 0),  -- paise a month, with tax
            tax_percent    integer NOT NULL DEFAULT 0,
            upfront        integer NOT NULL DEFAULT 0,  -- the difference paid at once for a larger plan, with tax
            status         text NOT NULL DEFAULT 'created' CHECK (status IN ('created', 'authenticated', 'active', 'pending',
                               'halted', 'paused', 'cancelled', 'completed', 'expired')),   -- as the provider says
            start_at       timestamptz,             -- of the first full payment. Empty: at once
            prepaid        boolean NOT NULL DEFAULT false,  -- the time before start_at is paid, and not a trial
            takes_over_at  timestamptz,             -- a smaller plan waits until the paid time is over
            current_end    timestamptz,
            past_due_since timestamptz,
            cancel         text CHECK (cancel IN ('now', 'end')),  -- what we want. Done when cancelled_at is set
            cancelled_at   timestamptz,
            keep_until     timestamptz,             -- paid time that outlives the subscription
            entitled_from  timestamptz,             -- its plan counts from here
            entitled_until timestamptz,             -- to here
            next_check_at  timestamptz DEFAULT now(),
            created_by     uuid REFERENCES users ON DELETE SET NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE (provider, external_id)
        );
        CREATE INDEX ON subscriptions (org_id, created_at);
        CREATE INDEX subscriptions_due ON subscriptions (next_check_at) WHERE next_check_at IS NOT NULL;
        SELECT enable_tenant_rls('subscriptions');

        CREATE TABLE invoices (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id          uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
            subscription_id uuid NOT NULL,
            external_id     text NOT NULL,
            payment_id      text,
            number          text NOT NULL UNIQUE,
            description     text NOT NULL,
            net             integer NOT NULL,
            total           integer NOT NULL,
            taxes           jsonb NOT NULL DEFAULT '[]',  -- [[name, paise]]
            seller          jsonb NOT NULL,               -- as they were on this day
            buyer           jsonb NOT NULL,
            paid_at         timestamptz NOT NULL,
            created_at      timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id), UNIQUE (org_id, external_id),
            FOREIGN KEY (org_id, subscription_id) REFERENCES subscriptions (org_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON invoices (org_id, paid_at);
        SELECT enable_tenant_rls('invoices');
        REVOKE UPDATE, DELETE ON invoices FROM clipforge_app;

        CREATE TABLE invoice_numbers (series text PRIMARY KEY, last integer NOT NULL);
        -- Without gaps: the number is only taken when the invoice is saved with it
        CREATE FUNCTION next_invoice_number(wanted text) RETURNS integer
            LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ INSERT INTO public.invoice_numbers AS n VALUES (wanted, 1)
                  ON CONFLICT (series) DO UPDATE SET last = n.last + 1 RETURNING last $$;

        CREATE TABLE provider_prices (       -- a price has to be known to the payment provider before it can be used
            provider    text NOT NULL,
            account     text NOT NULL,       -- test and live accounts have their own
            plan_id     text NOT NULL REFERENCES plans ON DELETE CASCADE,
            total       integer NOT NULL,
            external_id text NOT NULL,
            PRIMARY KEY (provider, account, plan_id, total)
        );
        GRANT SELECT, INSERT ON provider_prices TO clipforge_app;

        CREATE TABLE payment_events (        -- what the provider told us
            provider    text NOT NULL,
            event_id    text NOT NULL,
            kind        text NOT NULL,
            external_id text,                -- of the subscription
            workspace   uuid REFERENCES organizations ON DELETE CASCADE,
            received_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (provider, event_id)
        );
        CREATE INDEX ON payment_events (received_at);

        CREATE POLICY owner_reads ON subscriptions FOR SELECT TO CURRENT_USER USING (true);
        CREATE POLICY owner_reads ON billing_accounts FOR SELECT TO CURRENT_USER USING (true);

        CREATE FUNCTION plan_now(o uuid) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
            SELECT coalesce(
                (SELECT fixed_plan FROM public.billing_accounts WHERE org_id = o),
                (SELECT plan_id FROM public.subscriptions WHERE org_id = o AND entitled_from <= now()
                    AND (entitled_until IS NULL OR entitled_until > now()) ORDER BY entitled_from DESC, created_at DESC LIMIT 1),
                (SELECT CASE WHEN trial_ends_at > now() THEN 'trial' ELSE 'paused' END FROM public.billing_accounts
                    WHERE org_id = o AND trial_ends_at IS NOT NULL),
                (SELECT 'paused' FROM public.subscriptions WHERE org_id = o AND entitled_from <= now() LIMIT 1),
                'preview')
        $$;
        -- The app can't choose a plan. It can only have the right one put in place, in the workspace it is in
        CREATE FUNCTION apply_plan(OUT before text, OUT after text)
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            SELECT plan_id INTO before FROM public.organizations WHERE id = public.app_org() FOR UPDATE;
            after := public.plan_now(public.app_org());
            UPDATE public.organizations SET plan_id = after WHERE id = public.app_org() AND plan_id <> after;
        END $$;
        CREATE FUNCTION system_orgs_with_another_plan() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT id FROM public.organizations WHERE plan_id <> public.plan_now(id) $$;
        CREATE FUNCTION system_orgs_with_subscriptions_due() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.subscriptions WHERE next_check_at <= now() $$;
        CREATE FUNCTION system_orgs_with_trials_ending() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT b.org_id FROM public.billing_accounts b JOIN public.organizations o ON o.id = b.org_id
                  WHERE o.plan_id = 'trial' AND b.reminded_at IS NULL AND b.trial_ends_at < now() + interval '3 days' $$;
        -- Notes the event, and has the subscription looked up. False when this event was there before
        CREATE FUNCTION system_note_payment(prov text, event text, what text, sub text) RETURNS boolean
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE o uuid;
        BEGIN
            SELECT org_id INTO o FROM public.subscriptions WHERE provider = prov AND external_id = sub;
            INSERT INTO public.payment_events (provider, event_id, kind, external_id, workspace) VALUES (prov, event, what, sub, o)
                ON CONFLICT DO NOTHING;
            IF NOT FOUND THEN RETURN false; END IF;
            PERFORM set_config('app.org_id', coalesce(o::text, ''), true);
            UPDATE public.subscriptions SET next_check_at = now() WHERE org_id = o AND provider = prov AND external_id = sub;
            RETURN true;
        END $$;
        REVOKE ALL ON FUNCTION next_invoice_number, plan_now, apply_plan, system_orgs_with_another_plan,
            system_orgs_with_subscriptions_due, system_orgs_with_trials_ending, system_note_payment FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION next_invoice_number, apply_plan, system_orgs_with_another_plan,
            system_orgs_with_subscriptions_due, system_orgs_with_trials_ending, system_note_payment TO clipforge_app;

        -- Some news is about the workspace and not about a client
        ALTER TABLE notifications ALTER COLUMN client_id DROP NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE notifications NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE organizations NO FORCE ROW LEVEL SECURITY;
        DELETE FROM notifications WHERE client_id IS NULL;
        ALTER TABLE notifications ALTER COLUMN client_id SET NOT NULL;
        DROP FUNCTION system_note_payment(text, text, text, text);
        DROP FUNCTION system_orgs_with_trials_ending();
        DROP FUNCTION system_orgs_with_subscriptions_due();
        DROP FUNCTION system_orgs_with_another_plan();
        DROP FUNCTION apply_plan();
        DROP FUNCTION plan_now(uuid);
        DROP FUNCTION next_invoice_number(text);
        DROP TABLE payment_events, provider_prices, invoice_numbers, invoices, subscriptions, billing_accounts;
        ALTER TABLE users DROP COLUMN trial_used_at;
        UPDATE organizations SET plan_id = 'preview' WHERE plan_id IN ('trial', 'paused');
        ALTER TABLE notifications FORCE ROW LEVEL SECURITY;
        ALTER TABLE organizations FORCE ROW LEVEL SECURITY;
        DELETE FROM plans WHERE id IN ('trial', 'paused');
        ALTER TABLE plans DROP COLUMN price, DROP COLUMN position;
    """)
