"""A migrated PostgreSQL database for the hosted-edition tests.

Set TEST_DATABASE_URL to a login that may create databases and roles, for example
postgresql+psycopg://postgres:postgres@localhost/postgres. Without it these tests are skipped, except in CI, where a
missing database must not look like a pass.
"""
import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

URL = os.environ.get("TEST_DATABASE_URL", "")
if not URL and not os.environ.get("CI"):
    pytest.skip("TEST_DATABASE_URL is not set", allow_module_level=True)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, make_url, text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["url"] = url
    return cfg


@pytest.fixture(scope="session")
def database():
    """migrator: owns the tables and is no superuser, like on a managed database. app: the restricted login the
    application uses. owner: a superuser, so that tests can look at and prepare every workspace's rows."""
    name = f"cf_{uuid.uuid4().hex[:12]}"
    admin = create_engine(URL, isolation_level="AUTOCOMMIT")
    base = make_url(URL)
    owner_url = base.set(database=name).render_as_string(hide_password=False)
    migrator = f"{name}_owner"
    migrator_url = base.set(database=name, username=migrator, password="app").render_as_string(hide_password=False)
    app_url = base.set(database=name, username=name, password="app").render_as_string(hide_password=False)
    with admin.connect() as c:
        c.execute(text(f"CREATE ROLE {migrator} LOGIN CREATEROLE PASSWORD 'app'"))
        c.execute(text(f"CREATE DATABASE {name} OWNER {migrator}"))
    try:
        command.upgrade(alembic_config(migrator_url), "head")
        with admin.connect() as c:
            c.execute(text(f"CREATE ROLE {name} LOGIN PASSWORD 'app' IN ROLE clipforge_app"))
        yield SimpleNamespace(owner=owner_url, migrator=migrator_url, app=app_url)
    finally:
        with admin.connect() as c:
            c.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
            c.execute(text(f"DROP ROLE IF EXISTS {name}"))
            c.execute(text(f"DROP ROLE IF EXISTS {migrator}"))
        admin.dispose()


@pytest.fixture
def db(database, monkeypatch):
    """The app configured like production, on an empty database."""
    from app.config import get_settings
    from app.core.db import get_engine

    owner = create_engine(database.owner)
    with owner.begin() as c:
        c.execute(text("TRUNCATE users, organizations, rate_limits, unused_files CASCADE"))
    monkeypatch.setenv("DATABASE_URL", database.app)
    get_settings.cache_clear()
    get_engine.cache_clear()
    yield SimpleNamespace(owner=owner, migrator=database.migrator, app=get_engine())
    get_engine().dispose()
    get_engine.cache_clear()
    owner.dispose()
