"""Runs migrations as the owner of the tables: MIGRATION_DATABASE_URL, never the login the app uses."""
from alembic import context
from sqlalchemy import create_engine, pool

from app.config import get_settings
from app.modules.all_models import Base


def run() -> None:
    url = context.config.attributes.get("url") or get_settings().migration_database_url
    if not url:
        raise SystemExit("Set MIGRATION_DATABASE_URL to the login that owns the tables")
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported")
run()
