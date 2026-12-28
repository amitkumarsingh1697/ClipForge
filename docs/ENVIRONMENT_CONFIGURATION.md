# Environment configuration

Settings of the local edition are in the [README](../README.md#10-settings-env). This page covers the hosted edition, which is being built. **The local edition needs none of this.**

## Database

PostgreSQL 16 or newer, with two logins:

| Setting | Login | Used by |
|---|---|---|
| `MIGRATION_DATABASE_URL` | Owns the tables. Needs `CREATEROLE` for the first migration, or a `clipforge_app` role made beforehand | `alembic upgrade head`, before new code starts |
| `DATABASE_URL` | A member of `clipforge_app` and nothing else | The app |

The app refuses to start with a superuser, a role with `BYPASSRLS`, or the owner of the tables. PostgreSQL does not apply row-level security to those, so tenant isolation would be off without any sign.

```bash
pip install -r requirements-saas.txt
createdb clipforge
export MIGRATION_DATABASE_URL=postgresql+psycopg://owner:…@localhost/clipforge
alembic upgrade head
psql clipforge -c "CREATE ROLE clipforge_api LOGIN PASSWORD '…' IN ROLE clipforge_app"
export DATABASE_URL=postgresql+psycopg://clipforge_api:…@localhost/clipforge
```

## Adding a table

1. Write the model in its module. If the row belongs to a workspace, inherit `TenantOwned` and import it in `app/modules/all_models.py`.
2. Write the migration by hand in SQL. Give it `UNIQUE (org_id, id)`, reference parents by `(org_id, parent_id)`, and call `enable_tenant_rls('table')`.
3. Run the tests. They fail if the model and the migration differ, or if the table is not protected.

## Tests

```bash
export TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost/postgres   # may create databases and roles
pytest tests/test_tenancy.py
```

Each run makes its own database and removes it. Without the setting these tests are skipped on your computer. In CI they always run.
