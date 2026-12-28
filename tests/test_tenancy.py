"""F-2: two agencies in one database cannot reach each other's data, through the ORM or through plain SQL."""
import uuid

import pytest
from pg import ROOT, alembic_config, database, db  # noqa: F401

from alembic import command
from sqlalchemy import create_engine, delete, func, insert, inspect, select, text, update
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.db import UnsafeDatabaseRole, global_session, make_engine
from app.core.models import Base, TenantOwned
from app.core.tenancy import CrossTenantWrite, TenantSession, tenant_session
from app.modules.all_models import (AuditEvent, Brand, Client, ClientAssignment, ContentProject, Membership,
                                    Organization, Role, User)

A, B = uuid.UUID(int=0xA), uuid.UUID(int=0xB)


@pytest.fixture
def agencies(db):
    """Two agencies with the same shape: one owner, five clients, one brand each."""
    users = {}
    for org, name in ((A, "a"), (B, "b")):
        with global_session() as s:
            u = User(email=f"{name}@example.com", name=name)
            s.add(u)
        users[org] = u.id
        with tenant_session(org, u.id) as s:
            s.add(Organization(id=org, name=f"Agency {name}", slug=f"agency-{name}"))
            s.flush()
            role = Role(key="owner", name="Owner")
            s.add(role)
            s.flush()
            s.add(Membership(user_id=u.id, role_id=role.id))
            clients = [Client(name=f"Client {i}") for i in range(1, 6)]
            s.add_all(clients)
            s.flush()
            s.add_all([Brand(client_id=c.id, name=f"Brand of {c.name}") for c in clients])
    return users


def ids(org, model=Client):
    with tenant_session(org) as s:
        return [r.id for r in s.scalars(select(model).order_by(model.name))]


# ---------------------------------------------------------------- reading
def test_each_agency_sees_only_its_own(agencies):
    assert len(ids(A)) == len(ids(B)) == 5 and not set(ids(A)) & set(ids(B))
    with tenant_session(B) as s:
        assert s.get(Client, ids(A)[0]) is None
        assert s.scalar(select(func.count()).select_from(Client)) == 5
        assert s.scalar(select(Client).where(Client.id == ids(A)[0])) is None
        joined = s.scalars(select(Brand).join(Client, Client.id == Brand.client_id)).all()
        assert len(joined) == 5 and {x.org_id for x in joined} == {B}
        assert [o.id for o in s.scalars(select(Organization))] == [B]


def test_plain_sql_is_limited_by_the_database(agencies):
    with tenant_session(B) as s:
        assert s.execute(text("SELECT count(*) FROM clients")).scalar() == 5
        assert s.execute(text("SELECT count(*) FROM clients WHERE org_id = :a"), {"a": A}).scalar() == 0
        assert s.execute(text("UPDATE clients SET name = 'stolen' WHERE org_id = :a"), {"a": A}).rowcount == 0
        assert s.execute(text("DELETE FROM clients WHERE org_id = :a"), {"a": A}).rowcount == 0


def test_no_workspace_means_no_rows(agencies):
    with global_session() as s:
        for table in tenant_tables():
            assert s.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table


def test_the_workspace_does_not_follow_a_pooled_connection(agencies, db):
    with tenant_session(A) as s:
        pid = s.execute(text("SELECT pg_backend_pid()")).scalar()
    with db.app.connect() as c:
        assert c.execute(text("SELECT pg_backend_pid()")).scalar() == pid  # the same connection, reused
        assert not c.execute(text("SELECT current_setting('app.org_id', true)")).scalar()
        assert c.execute(text("SELECT count(*) FROM clients")).scalar() == 0


def test_workspace_is_set_again_after_a_commit_or_rollback(agencies):
    with TenantSession(A) as s:
        for end in (s.commit, s.rollback):
            assert s.scalar(select(func.count()).select_from(Client)) == 5
            end()
        assert s.execute(text("SELECT count(*) FROM clients")).scalar() == 5


def test_workspace_switcher_lists_only_your_own(agencies):
    with db_user(agencies[A]) as c:
        assert [r[0] for r in c.execute(text("SELECT id FROM organizations"))] == [A]
        assert c.execute(text("SELECT count(*) FROM memberships")).scalar() == 1
        assert c.execute(text("SELECT count(*) FROM clients")).scalar() == 0


def db_user(user_id):
    from contextlib import contextmanager

    @contextmanager
    def connect():
        with global_session() as s:
            s.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user_id)})
            yield s
    return connect()


# ---------------------------------------------------------------- writing
def test_bulk_changes_stay_in_the_workspace(agencies):
    with tenant_session(B) as s:
        assert s.execute(update(Client).values(name="renamed")).rowcount == 5
        assert s.execute(delete(Brand)).rowcount == 5
    with tenant_session(A) as s:
        assert s.scalar(select(func.count()).select_from(Client).where(Client.name == "renamed")) == 0
        assert s.scalar(select(func.count()).select_from(Brand)) == 5


def test_rows_cannot_be_planted_in_another_workspace(agencies):
    with pytest.raises(CrossTenantWrite), tenant_session(B) as s:
        s.add(Client(org_id=A, name="planted"))
    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(B) as s:
        s.execute(insert(Client).values(org_id=A, name="planted"))
    with pytest.raises(ProgrammingError, match="row-level security"), tenant_session(B) as s:
        s.execute(text("UPDATE clients SET org_id = :a"), {"a": A})
    assert len(ids(A)) == 5


def test_references_cannot_cross_agencies_or_clients(agencies):
    a_client, (c1, c2, *_) = ids(A)[0], ids(B)
    with pytest.raises(IntegrityError), tenant_session(B) as s:
        s.add(Brand(client_id=a_client, name="x"))
    with tenant_session(B) as s:
        brand1 = s.scalar(select(Brand.id).where(Brand.client_id == c1))
        s.add(ContentProject(client_id=c1, brand_id=brand1, name="fine"))
    with pytest.raises(IntegrityError), tenant_session(B) as s:  # client 2's project with client 1's brand
        s.add(ContentProject(client_id=c2, brand_id=brand1, name="mixed up"))
    with tenant_session(A) as s:
        a_member = s.scalar(select(Membership.id))
    with pytest.raises(IntegrityError), tenant_session(B) as s:
        s.add(ClientAssignment(client_id=c1, membership_id=a_member))


def test_audit_log_is_append_only(agencies):
    with tenant_session(A) as s:
        s.add(AuditEvent(actor_label="a", action="client.created", subject_type="client", subject_id="1"))
    for sql in ("DELETE FROM audit_events", "UPDATE audit_events SET action = 'x'", "TRUNCATE audit_events"):
        with pytest.raises(ProgrammingError, match="permission denied"), tenant_session(A) as s:
            s.execute(text(sql))


def test_a_failed_transaction_leaves_nothing(agencies):
    with pytest.raises(ZeroDivisionError), tenant_session(A) as s:
        s.add(Client(name="half done"))
        s.flush()
        1 / 0  # noqa: B018
    assert len(ids(A)) == 5


# ---------------------------------------------------------------- the rules every table must follow
def tenant_tables():
    return sorted(m.local_table.name for m in Base.registry.mappers if issubclass(m.class_, TenantOwned))


def test_every_tenant_table_is_protected(db):
    with db.owner.connect() as c:
        with_org = set(c.scalars(text("SELECT table_name FROM information_schema.columns"
                                      " WHERE table_schema = 'public' AND column_name = 'org_id'")))
        assert with_org == set(tenant_tables())  # a model that forgot TenantOwned fails here
        rls = dict(c.execute(text("SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class"
                                  " WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'")).all())
        assert all(rls[t] for t in with_org | {"organizations"})
        policies = {t: (u, w) for t, u, w in c.execute(text(
            "SELECT tablename, qual, with_check FROM pg_policies WHERE policyname = 'tenant'"))}
        assert all(policies[t] == ("(org_id = app_org())",) * 2 for t in with_org)
        nullable = set(c.scalars(text("SELECT table_name FROM information_schema.columns WHERE column_name = 'org_id'"
                                      " AND table_schema = 'public' AND is_nullable = 'YES'")))
        assert not nullable
    insp = inspect(db.owner)
    for t in with_org:
        for fk in insp.get_foreign_keys(t):
            if fk["referred_table"] in with_org:  # children point at (org_id, id), never at id alone
                assert "org_id" in fk["constrained_columns"], f"{t} -> {fk['referred_table']}"


def test_models_match_the_migrations(database):
    command.check(alembic_config(database.migrator))


def test_migrations_can_be_undone_and_applied_again(database):
    cfg = alembic_config(database.migrator)
    command.downgrade(cfg, "base")
    engine = create_engine(database.migrator)
    assert inspect(engine).get_table_names() == ["alembic_version"]
    engine.dispose()
    command.upgrade(cfg, "head")


# ---------------------------------------------------------------- starting with the wrong login
def test_refuses_a_login_that_can_bypass_isolation(database):
    for url in (database.owner, database.migrator):
        with pytest.raises(UnsafeDatabaseRole):
            make_engine(url)
    make_engine(database.app).dispose()


def test_a_session_needs_a_real_workspace_id(db):
    for bad in (None, "", str(A)):
        with pytest.raises(TypeError):
            TenantSession(bad)


def test_the_local_edition_does_not_need_any_of_this():
    import subprocess
    import sys

    code = ("import sys\nfor m in ('sqlalchemy', 'alembic', 'psycopg'): sys.modules[m] = None\n"
            "import app.main, app.cli, app.pipeline")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
