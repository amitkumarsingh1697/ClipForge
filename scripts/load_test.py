"""How the hosted edition holds up with many agencies at the same time. Results: docs/TEST_REPORT.md

    export DEV_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost/postgres   # may create databases and roles
    python scripts/load_test.py --agencies 200 --people 50 150 300

It makes its own database, fills it with made-up agencies, starts the API as in production, and lets people click
through the pages a workspace has: each opens one, reads for a few seconds, and opens the next. Everything is removed
at the end. The people share this computer with the API and the database, so a server of its own is a little faster.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from dev_hosted import ROOT, database, drop  # next to this file; it also puts the app on the path

import httpx  # noqa: E402
from sqlalchemy import create_engine, make_url, text  # noqa: E402

COOKIE = "clipforge"  # on http://localhost
MEMBERS = 5
SESSION = "load-{n}-{m}"

# One workspace of an agency with 10 clients, after about a year: 1,000 clips, 1,500 posts, 5 people
SEED = """
CREATE TEMP TABLE o AS SELECT gen_random_uuid() AS id, n FROM generate_series(1, :agencies) n;
INSERT INTO organizations (id, name, slug, plan_id) SELECT id, 'Agency ' || n, 'agency-' || n, 'scale' FROM o;
CREATE TEMP TABLE r AS SELECT gen_random_uuid() AS id, o.id AS org, k.key, o.n FROM o, (VALUES ('owner'), ('editor')) k(key);
INSERT INTO roles (id, org_id, key, name, permissions, all_clients, is_external, is_system)
    SELECT id, org, key, key, CAST(CASE key WHEN 'owner' THEN :owner ELSE :editor END AS text[]), key = 'owner', false, true FROM r;
CREATE TEMP TABLE m AS SELECT gen_random_uuid() AS id, gen_random_uuid() AS usr, o.id AS org, o.n, k FROM o, generate_series(1, :members) k;
INSERT INTO users (id, email, name, email_verified_at) SELECT usr, 'p' || k || '@agency' || n || '.example', 'Person ' || k, now() FROM m;
INSERT INTO memberships (id, org_id, user_id, role_id) SELECT m.id, m.org, m.usr, r.id FROM m JOIN r ON r.org = m.org AND r.key = CASE m.k WHEN 1 THEN 'owner' ELSE 'editor' END;
INSERT INTO sessions (user_id, token_hash, expires_at) SELECT usr, sha256(convert_to('load-' || n || '-' || k, 'UTF8')), now() + interval '1 day' FROM m;
CREATE TEMP TABLE c AS SELECT gen_random_uuid() AS id, gen_random_uuid() AS brand, gen_random_uuid() AS account, o.id AS org, k FROM o, generate_series(1, 10) k;
INSERT INTO clients (id, org_id, name) SELECT id, org, 'Client ' || k FROM c;
INSERT INTO client_assignments (org_id, membership_id, client_id) SELECT m.org, m.id, c.id FROM m JOIN c ON c.org = m.org AND (c.k + m.k) % 2 = 0 WHERE m.k > 1;
INSERT INTO brands (id, org_id, client_id, name) SELECT brand, org, id, 'Brand' FROM c;
INSERT INTO social_accounts (id, org_id, client_id, platform, external_id, display_name, status) SELECT account, org, id, 'youtube', id::text, 'Channel ' || k, 'needs_reconnect' FROM c;
CREATE TEMP TABLE p AS SELECT gen_random_uuid() AS id, gen_random_uuid() AS source, c.org, c.id AS client, c.brand, c.account, c.k, j FROM c, generate_series(1, 10) j;
INSERT INTO content_projects (id, org_id, client_id, brand_id, name, stage, due_at, created_at)
    SELECT id, org, client, brand, 'Episode ' || j, (ARRAY['production','internal_review','published','approved'])[1 + j % 4], now() + (j - 5) * interval '1 day', now() - j * interval '30 days' FROM p;
INSERT INTO source_videos (id, org_id, client_id, project_id, origin, title, object_key, bytes, duration_s, status, created_at)
    SELECT source, org, client, id, 'upload', 'Episode ' || j, 'org/' || org || '/' || source, 1000000000, 3600, 'ready', now() - j * interval '30 days' FROM p;
CREATE TEMP TABLE x AS SELECT gen_random_uuid() AS id, gen_random_uuid() AS version, p.org, p.client, p.id AS project, p.source, p.account, p.j, i, now() - (p.j * 30 - i) * interval '1 day' AS made FROM p, generate_series(1, 10) i;
INSERT INTO clips (id, org_id, client_id, project_id, source_id, title, format, start_s, end_s, score, render_status, review_status, created_at, current_version_id)
    SELECT id, org, client, project, source, 'Clip ' || i, 'vertical', i * 60, i * 60 + 40, i, 'ready', (ARRAY['draft','internal_review','approved','approved'])[1 + i % 4], made, version FROM x;
INSERT INTO clip_versions (id, org_id, clip_id, version, edit_spec, content_hash, video_key, cover_key, bytes, duration_s, width, height, video_sha256, created_at)
    SELECT version, org, id, 1, '{}', sha256('x'), 'org/' || org || '/' || id || '.mp4', 'org/' || org || '/' || id || '.jpg', 20000000, 40, 1080, 1920, sha256('x'), made FROM x;
INSERT INTO approval_requests (org_id, client_id, clip_id, version_id, stage, status, requested_label, created_at)
    SELECT org, client, id, version, 'internal', 'pending', 'Person 2 <p@example.com>', made FROM x WHERE i % 4 = 1;
INSERT INTO posts (id, org_id, client_id, clip_id, version_id, social_account_id, title, publish_at, status, published_at, created_at)
    SELECT gen_random_uuid(), org, client, id, version, account, 'Clip', made + interval '2 days', CASE WHEN made < now() - interval '2 days' THEN 'published' ELSE 'cancelled' END,
           CASE WHEN made < now() - interval '2 days' THEN made + interval '2 days' END, made FROM x;
INSERT INTO post_numbers (org_id, post_id, client_id, social_account_id, captured_at, views, likes)
    SELECT org_id, id, client_id, social_account_id, now(), 1000, 50 FROM posts WHERE status = 'published';
INSERT INTO analytics_snapshots (org_id, post_id, captured_at, views, likes)
    SELECT org_id, id, published_at + d * interval '1 day', d * 100, d * 5 FROM posts, generate_series(1, 15) d WHERE status = 'published';
INSERT INTO processing_jobs (org_id, client_id, kind, subject_id, status, idempotency_key, finished_at, created_at)
    SELECT org, client, 'render', id, 'succeeded', id::text, made, made FROM x;
INSERT INTO usage_records (org_id, client_id, metric, quantity, idempotency_key, occurred_at) SELECT org, client, 'render_seconds', 40, id::text, made FROM x;
INSERT INTO notifications (org_id, client_id, clip_id, membership_id, event_key, kind, text, path, in_app, created_at)
    SELECT x.org, x.client, x.id, m.id, x.id::text, 'assigned', 'Something happened', '/x', true, x.made FROM x JOIN m ON m.org = x.org WHERE x.i <= 3;
INSERT INTO audit_events (org_id, client_id, actor_label, action, subject_type, subject_id, occurred_at)
    SELECT org, client, 'Person', 'clip.made', 'clip', id::text, made FROM x
"""


def seed(owner: str, agencies: int) -> dict[int, dict]:
    from app.modules.workspaces.permissions import SYSTEM_ROLES

    engine = create_engine(owner, isolation_level="AUTOCOMMIT")
    values = {"agencies": agencies, "members": MEMBERS, "owner": sorted(SYSTEM_ROLES["owner"].permissions), "editor": sorted(SYSTEM_ROLES["editor"].permissions)}
    with engine.connect() as c:
        c.execute(text("SET session_replication_role = replica"))  # no foreign keys while filling, which is much faster
        for statement in SEED.split(";\n"):
            c.execute(text(statement), {k: v for k, v in values.items() if f":{k}" in statement})
        c.execute(text("VACUUM ANALYZE"))
        found: dict[int, dict] = {}
        for n, org, client, project, clip in c.execute(text(
                "SELECT DISTINCT ON (o.n) o.n, o.id, c.id, x.project, x.id FROM o JOIN c ON c.org = o.id AND c.k = 1 JOIN x ON x.client = c.id ORDER BY o.n, x.made DESC")):
            found[n] = {"org": org, "client": client, "project": project, "clip": clip}
    engine.dispose()
    return found


def pages(w: dict) -> dict[str, list[str]]:
    """What the web app asks for when somebody opens each page (web/src)."""
    now = datetime.now(UTC).replace(microsecond=0)
    month = f"start={(now - timedelta(days=15)):%Y-%m-%dT%H:%M:%SZ}&end={(now + timedelta(days=20)):%Y-%m-%dT%H:%M:%SZ}"
    return {
        "Dashboard": ["/dashboard", "/work", "/analytics/insights", "/notifications"],
        "Library": ["/clips?limit=50", "/clients", "/jobs"],
        "Project": [f"/projects/{w['project']}", f"/sources?project_id={w['project']}", f"/clips?project_id={w['project']}"],
        "Review": ["/approvals", f"/clips/{w['clip']}", f"/clips/{w['clip']}/versions", f"/clips/{w['clip']}/comments"],
        "Calendar": [f"/posts?{month}", "/clips?unplanned=true&review_status=approved"],
        "Analytics": ["/analytics/overview", f"/analytics/clients/{w['client']}"],
    }


async def somebody(c: httpx.AsyncClient, workspaces: dict[int, dict], until: float, took: dict, wrong: Counter, pause: float) -> None:
    n, m = random.choice(list(workspaces)), random.randint(1, MEMBERS)
    w = workspaces[n]
    cookies = {"Cookie": f"{COOKIE}={SESSION.format(n=n, m=m)}", "X-Forwarded-For": f"10.{n >> 8}.{n & 255}.1"}  # each agency has its own network
    allowed = pages(w)
    if m > 1:  # editors see no numbers of posts
        del allowed["Analytics"]
        allowed["Dashboard"].remove("/analytics/insights")
    if m > 1 and (1 + m) % 2:  # this editor doesn't work for the client of these pages
        allowed = {k: v for k, v in allowed.items() if k in ("Dashboard", "Library", "Calendar")}
    await asyncio.sleep(random.uniform(0, pause * 2))
    while time.monotonic() < until:
        page = random.choice(list(allowed))

        async def ask(path: str) -> None:
            t = time.perf_counter()
            try:
                r = await c.get(f"/api/v1/orgs/{w['org']}{path}", headers=cookies)
                if r.status_code != 200:
                    wrong[f"{r.status_code} {path.partition('?')[0].replace(str(w['client']), '…').replace(str(w['clip']), '…').replace(str(w['project']), '…')}"] += 1
            except httpx.HTTPError as e:
                wrong[type(e).__name__] += 1
            took[path.partition("?")[0].replace(str(w["client"]), "…").replace(str(w["clip"]), "…").replace(str(w["project"]), "…")].append(time.perf_counter() - t)
        t = time.perf_counter()
        await asyncio.gather(*map(ask, allowed[page]))
        took[f"page {page}"].append(time.perf_counter() - t)
        await asyncio.sleep(random.uniform(pause * 0.5, pause * 1.5))


def process(pid: int) -> tuple[float, int]:
    """(seconds of CPU so far, MB of memory)"""
    total, memory = 0.0, 0
    for line in subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "rss=", "-o", "time="], capture_output=True, text=True, check=True).stdout.splitlines():
        own, parent, used, spent = line.split()
        if pid in (int(own), int(parent)):  # with several processes, the first one only watches the others
            seconds = 0.0
            for part in spent.replace("-", ":").split(":"):
                seconds = seconds * 60 + float(part)
            total, memory = total + seconds, memory + int(used)
    return total, memory >> 10


def at(values: list[float], share: float) -> float:
    return sorted(values)[min(len(values) - 1, int(len(values) * share))] * 1000


async def measure(url: str, workspaces: dict[int, dict], people: int, seconds: float, pause: float, details: bool, api: int) -> int:
    took: dict[str, list[float]] = defaultdict(list)
    wrong: Counter = Counter()
    async with httpx.AsyncClient(base_url=url, timeout=60, limits=httpx.Limits(max_connections=None)) as c:
        cpu, start = process(api)[0], time.monotonic()
        await asyncio.gather(*(somebody(c, workspaces, start + seconds, took, wrong, pause) for _ in range(people)))
        lasted = time.monotonic() - start
        spent, memory = process(api)
    single = [x for k, v in took.items() if not k.startswith("page ") for x in v]
    print(f"\n{people} people: {len(single) / lasted:.0f} requests a second, half under {at(single, .5):.0f} ms, 95% under {at(single, .95):.0f} ms, "
          f"99% under {at(single, .99):.0f} ms. {sum(wrong.values())} errors. API: {(spent - cpu) / lasted:.0%} of a CPU, {memory} MB", flush=True)
    if details:
        for k, v in sorted(took.items(), key=lambda x: -at(x[1], .95)):
            print(f"  {k:46} {len(v):6}  half {at(v, .5):6.0f} ms   95% {at(v, .95):6.0f} ms")
    for k, v in wrong.most_common(8):
        print(f"  ERROR {v} x {k}")
    return sum(wrong.values())


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--agencies", type=int, default=200)
    p.add_argument("--people", type=int, nargs="+", default=[50, 150, 300], help="who click at the same time, one round for each number")
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--pause", type=float, default=4, help="seconds between two pages, on average")
    p.add_argument("--processes", type=int, default=2, help="of the API, as API_PROCESSES in deploy/")
    p.add_argument("--details", action="store_true", help="every address on its own")
    p.add_argument("--port", type=int, default=8290)
    a = p.parse_args()
    url = os.environ.get("DEV_DATABASE_URL") or os.environ.get("TEST_DATABASE_URL")
    if not url:
        p.error("set DEV_DATABASE_URL to a PostgreSQL login that may create databases")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    name = f"cfdev_{secrets.token_hex(4)}"
    api, here = None, f"http://localhost:{a.port}"
    with tempfile.TemporaryDirectory(prefix="clipforge-load-") as folder:
        try:
            env = os.environ | {"DATABASE_URL": database(url, name, secrets.token_hex(16)), "PUBLIC_URL": here, "PYTHONPATH": str(ROOT), "DATA_DIR": folder, "WORK_DIR": folder,
                                "STORAGE_ENDPOINT": "http://localhost:1", "STORAGE_BUCKET": "load", "STORAGE_ACCESS_KEY": "x", "STORAGE_SECRET_KEY": "xxxxxxxx", "STORAGE_REGION": "us-east-1"}
            t = time.monotonic()
            workspaces = seed(make_url(url).set(database=name).render_as_string(hide_password=False), a.agencies)
            print(f"{a.agencies} agencies with {a.agencies * 1000:,} clips, made in {time.monotonic() - t:.0f} s", flush=True)
            api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.hosted:create_app", "--factory", "--port", str(a.port), "--no-access-log",
                                    "--workers", str(a.processes)], cwd=ROOT, env=env)
            for _ in range(100):
                try:
                    if httpx.get(f"{here}/health", timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.3)
            asyncio.run(measure(here, workspaces, 5, 5, 0.5, False, api.pid))  # warm up
            return min(1, sum(asyncio.run(measure(here, workspaces, n, a.seconds, a.pause, a.details, api.pid)) for n in a.people))
        finally:
            if api:
                api.terminate()
                api.wait(20)
            drop(url, name)


if __name__ == "__main__":
    sys.exit(main())
