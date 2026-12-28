"""Brand logos, sources made from uploads, and clean-up of files."""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE brands ADD COLUMN logo_key text;
        -- Deleting a client removes its brands and projects, in any order: the link between them is checked at the end
        ALTER TABLE content_projects ADD FOREIGN KEY (org_id, client_id) REFERENCES clients (org_id, id) ON DELETE CASCADE;
        ALTER TABLE content_projects ALTER CONSTRAINT content_projects_org_id_client_id_brand_id_fkey
            DEFERRABLE INITIALLY DEFERRED;
        ALTER TABLE clip_versions ADD COLUMN video_sha256 bytea NOT NULL;  -- one file can serve several versions
        ALTER TABLE source_videos ADD UNIQUE (object_key);
        ALTER TABLE uploads DROP CONSTRAINT uploads_status_check;
        ALTER TABLE uploads ADD CONSTRAINT uploads_status_check CHECK (status IN ('open', 'complete', 'used'));
        DROP INDEX uploads_open_idx;
        CREATE INDEX uploads_unused_idx ON uploads (expires_at) WHERE status <> 'used';
        CREATE OR REPLACE FUNCTION system_orgs_with_expired_uploads() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.uploads WHERE status <> 'used' AND expires_at < now() $$;

        CREATE TABLE unused_files (                 -- files whose row is gone; workers delete them from storage
            id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id     uuid NOT NULL,               -- no foreign key: this outlives a deleted workspace
            object_key text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, id)
        );
        SELECT enable_tenant_rls('unused_files');

        -- In the database, so that it also works when a whole client is deleted. The columns are the arguments.
        CREATE FUNCTION note_unused_files() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        DECLARE col text; old_key text; new_key text;
        BEGIN
            FOREACH col IN ARRAY TG_ARGV LOOP
                old_key := to_jsonb(OLD) ->> col;
                new_key := CASE WHEN TG_OP = 'UPDATE' THEN to_jsonb(NEW) ->> col END;
                IF old_key IS NOT NULL AND old_key IS DISTINCT FROM new_key THEN
                    INSERT INTO unused_files (org_id, object_key) VALUES (OLD.org_id, old_key);
                END IF;
            END LOOP;
            RETURN NULL;
        END $$;
        CREATE TRIGGER unused_files AFTER DELETE OR UPDATE OF logo_key ON brands
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('logo_key');
        CREATE TRIGGER unused_files AFTER DELETE OR UPDATE OF object_key ON source_videos
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('object_key');
        CREATE TRIGGER unused_files AFTER DELETE ON clip_versions
            FOR EACH ROW EXECUTE FUNCTION note_unused_files('video_key', 'cover_key');
        CREATE TRIGGER unused_files AFTER DELETE ON uploads
            FOR EACH ROW WHEN (OLD.status = 'complete') EXECUTE FUNCTION note_unused_files('object_key');

        CREATE POLICY owner_reads ON unused_files FOR SELECT TO CURRENT_USER USING (true);
        CREATE POLICY owner_reads ON source_videos FOR SELECT TO CURRENT_USER USING (true);
        CREATE POLICY owner_reads ON organizations FOR SELECT TO CURRENT_USER USING (true);
        CREATE FUNCTION system_orgs_with_unused_files() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.unused_files $$;
        CREATE FUNCTION system_orgs_with_old_sources() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT v.org_id FROM public.source_videos v JOIN public.organizations o ON o.id = v.org_id
                  WHERE v.object_key IS NOT NULL AND v.created_at < now() - make_interval(days => o.retention_days) $$;
        REVOKE ALL ON FUNCTION system_orgs_with_unused_files, system_orgs_with_old_sources FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION system_orgs_with_unused_files, system_orgs_with_old_sources TO clipforge_app;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER unused_files ON brands;
        DROP TRIGGER unused_files ON source_videos;
        DROP TRIGGER unused_files ON clip_versions;
        DROP TRIGGER unused_files ON uploads;
        DROP FUNCTION note_unused_files();
        DROP FUNCTION system_orgs_with_unused_files();
        DROP FUNCTION system_orgs_with_old_sources();
        DROP POLICY owner_reads ON source_videos;
        DROP POLICY owner_reads ON organizations;
        DROP TABLE unused_files;
        CREATE OR REPLACE FUNCTION system_orgs_with_expired_uploads() RETURNS SETOF uuid
            LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
            AS $$ SELECT DISTINCT org_id FROM public.uploads WHERE status = 'open' AND expires_at < now() $$;
        DROP INDEX uploads_unused_idx;
        CREATE INDEX uploads_open_idx ON uploads (expires_at) WHERE status = 'open';
        UPDATE uploads SET status = 'complete' WHERE status = 'used';
        ALTER TABLE uploads DROP CONSTRAINT uploads_status_check;
        ALTER TABLE uploads ADD CONSTRAINT uploads_status_check CHECK (status IN ('open', 'complete'));
        ALTER TABLE source_videos DROP CONSTRAINT source_videos_object_key_key;
        ALTER TABLE clip_versions DROP COLUMN video_sha256;
        ALTER TABLE content_projects ALTER CONSTRAINT content_projects_org_id_client_id_brand_id_fkey NOT DEFERRABLE;
        ALTER TABLE content_projects DROP CONSTRAINT content_projects_org_id_client_id_fkey;
        ALTER TABLE brands DROP COLUMN logo_key;
    """)
