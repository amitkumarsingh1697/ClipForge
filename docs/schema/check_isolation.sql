-- Loads two agencies as the runtime role and proves the database itself keeps them apart.
-- Any failed check raises an error. Run with: psql -v ON_ERROR_STOP=1 -f design_v1.sql -f check_isolation.sql
BEGIN;
INSERT INTO users (id, email, name) VALUES
  ('00000000-0000-0000-0000-0000000000a1', 'a@example.com', 'Owner A'),
  ('00000000-0000-0000-0000-0000000000b1', 'b@example.com', 'Owner B');
SET LOCAL ROLE clipforge_app;

DO $$
DECLARE a uuid := '00000000-0000-0000-0000-00000000000a'; b uuid := '00000000-0000-0000-0000-00000000000b';
        o uuid; r uuid; c uuid; ca uuid; n integer; ok boolean;
BEGIN
    FOREACH o IN ARRAY ARRAY[a, b] LOOP
        PERFORM set_config('app.org_id', o::text, true);
        INSERT INTO organizations (id, name, slug) VALUES (o, 'Agency ' || o, 'agency-' || o);
        INSERT INTO roles (org_id, key, name) VALUES (o, 'owner', 'Agency Owner') RETURNING id INTO r;
        INSERT INTO memberships (org_id, user_id, role_id) VALUES (o,
            CASE WHEN o = a THEN '00000000-0000-0000-0000-0000000000a1' ELSE '00000000-0000-0000-0000-0000000000b1' END::uuid, r);
        INSERT INTO clients (org_id, name) SELECT o, 'Client ' || g FROM generate_series(1, 5) g;
    END LOOP;

    PERFORM set_config('app.org_id', a::text, true);
    SELECT count(*) INTO n FROM clients;
    ASSERT n = 5, 'A must see exactly its own 5 clients';
    SELECT id INTO ca FROM clients LIMIT 1;

    PERFORM set_config('app.org_id', b::text, true);
    UPDATE clients SET name = 'stolen' WHERE id = ca; GET DIAGNOSTICS n = ROW_COUNT;
    ASSERT n = 0, 'B must not update a client of A';
    DELETE FROM clients WHERE id = ca; GET DIAGNOSTICS n = ROW_COUNT;
    ASSERT n = 0, 'B must not delete a client of A';

    ok := false;
    BEGIN INSERT INTO clients (org_id, name) VALUES (a, 'planted'); EXCEPTION WHEN insufficient_privilege THEN ok := true; END;
    ASSERT ok, 'B must not insert into A';

    ok := false;  -- composite foreign key: B cannot attach a brand to a client of A even knowing its id
    BEGIN INSERT INTO brands (org_id, client_id, name) VALUES (b, ca, 'x'); EXCEPTION WHEN foreign_key_violation THEN ok := true; END;
    ASSERT ok, 'a brand must not point at another tenant''s client';

    ok := false;  -- inside one agency: client 2's campaign cannot use client 1's brand
    SELECT id INTO c FROM clients ORDER BY name LIMIT 1;
    INSERT INTO brands (org_id, client_id, name) VALUES (b, c, 'Brand 1') RETURNING id INTO r;
    SELECT id INTO c FROM clients ORDER BY name OFFSET 1 LIMIT 1;
    BEGIN INSERT INTO campaigns (org_id, client_id, brand_id, name) VALUES (b, c, r, 'x');
    EXCEPTION WHEN foreign_key_violation THEN ok := true; END;
    ASSERT ok, 'a campaign must not use another client''s brand';

    INSERT INTO audit_events (org_id, actor_label, action, subject_type, subject_id) VALUES (b, 'B', 'x', 'y', 'z');
    ok := false;
    BEGIN DELETE FROM audit_events; EXCEPTION WHEN insufficient_privilege THEN ok := true; END;
    ASSERT ok, 'audit events must be append-only';

    PERFORM set_config('app.org_id', '', true);
    SELECT count(*) INTO n FROM clients;
    ASSERT n = 0, 'no tenant set must mean no rows, not all rows';
    PERFORM set_config('app.user_id', '00000000-0000-0000-0000-0000000000a1', true);
    SELECT count(*) INTO n FROM organizations;
    ASSERT n = 1, 'the workspace switcher lists only the user''s own workspaces';
    RAISE NOTICE 'tenant isolation checks passed';
END $$;
ROLLBACK;
