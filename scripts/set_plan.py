#!/usr/bin/env python3
"""Give a workspace a plan by hand, for example Enterprise:  python scripts/set_plan.py <workspace id> <plan>

It stays, whatever the workspace pays or doesn't pay. With "auto", its trial and its subscription count again.

Needs MIGRATION_DATABASE_URL, the login that owns the tables. The app itself is not allowed to do this.
"""
import os
import sys
import uuid

from sqlalchemy import create_engine, text


def set_plan(url: str, org_id: uuid.UUID, plan: str) -> str:
    with create_engine(url).begin() as c:
        if plan != "auto" and c.scalar(text("SELECT 1 FROM plans WHERE id = :p AND active"), {"p": plan}) is None:
            raise SystemExit(f"Unknown plan. There are: {', '.join(c.scalars(text('SELECT id FROM plans WHERE active')))}")
        c.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)})
        name = c.scalar(text("SELECT name FROM organizations WHERE id = :o"), {"o": org_id})
        if name is None:
            raise SystemExit("There is no such workspace.")
        c.execute(text("INSERT INTO billing_accounts (org_id, fixed_plan) VALUES (:o, nullif(:p, 'auto'))"
                       " ON CONFLICT (org_id) DO UPDATE SET fixed_plan = excluded.fixed_plan"), {"p": plan, "o": org_id})
        c.execute(text("SELECT * FROM apply_plan()"))
        return name


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print(f"{set_plan(os.environ['MIGRATION_DATABASE_URL'], uuid.UUID(sys.argv[1]), sys.argv[2])}: {sys.argv[2]}")
