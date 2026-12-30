#!/usr/bin/env python3
"""Makes the login in DATABASE_URL, or gives it that password:  python scripts/app_login.py

It is a member of clipforge_app and nothing else, as the app insists. Needs MIGRATION_DATABASE_URL too.
"""
import os

import psycopg
from psycopg import sql
from sqlalchemy import make_url

wanted = make_url(os.environ["DATABASE_URL"])
owner = make_url(os.environ["MIGRATION_DATABASE_URL"]).set(drivername="postgresql").render_as_string(hide_password=False)
with psycopg.connect(owner) as c:
    known = c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [wanted.username]).fetchone()
    c.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}" if known else "CREATE ROLE {} LOGIN PASSWORD {}").format(
        sql.Identifier(wanted.username), sql.Literal(wanted.password)))
    c.execute(sql.SQL("GRANT clipforge_app TO {}").format(sql.Identifier(wanted.username)))
print(f"The login {wanted.username} is ready.")
