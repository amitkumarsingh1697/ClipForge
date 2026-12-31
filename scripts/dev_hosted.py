"""Runs the whole hosted edition on this computer, for trying it out, developing and the browser tests.

    export DEV_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost/postgres   # may create databases and roles
    python scripts/dev_hosted.py                 then open http://localhost:8080

It makes its own database and a small storage server, and prints the links of the emails it would send. Everything is
removed when it stops. Never use it for customers.
Needs requirements-dev.lock, ffmpeg, and the built web app (cd web && npm ci && npm run build).
"""
from __future__ import annotations

import argparse
import base64
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from email import message_from_bytes, policy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import boto3  # noqa: E402
import platform_double  # noqa: E402  next to this file
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, make_url, text  # noqa: E402


def database(url: str, name: str, password: str) -> str:
    """A migrated database with the restricted login that the app insists on."""
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}):
            c.execute(text(f"CREATE DATABASE {name}"))
        config = Config(str(ROOT / "alembic.ini"))
        config.attributes["url"] = make_url(url).set(database=name).render_as_string(hide_password=False)
        command.upgrade(config, "head")
        if not c.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": name}):
            c.execute(text(f"CREATE ROLE {name} LOGIN IN ROLE clipforge_app"))
        c.execute(text(f"ALTER ROLE {name} PASSWORD '{password}'"))
    admin.dispose()
    return make_url(url).set(database=name, username=name, password=password).render_as_string(hide_password=False)


def drop(url: str, name: str) -> None:
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        c.execute(text(f"DROP ROLE IF EXISTS {name}"))
    admin.dispose()


def storage_server(port: int) -> None:
    """moto keeps the files in memory, which is enough here."""
    from moto.server import ThreadedMotoServer

    ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False).start()


def show_mails(outbox: Path, seen: set[Path]) -> None:
    for f in sorted(outbox.glob("*.eml")) if outbox.is_dir() else ():
        if f not in seen:
            seen.add(f)
            mail = message_from_bytes(f.read_bytes(), policy=policy.default)
            link = re.search(r"https?://\S+", mail.get_content())
            print(f"\nEmail to {mail['To']}: {mail['Subject']}\n  {link[0] if link else ''}\n", flush=True)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--public-port", type=int, help="the port in the browser, when it is not --port (npm run dev: 5173)")
    p.add_argument("--no-worker", action="store_true", help="videos then wait in the queue")
    a = p.parse_args()
    url = os.environ.get("DEV_DATABASE_URL") or os.environ.get("TEST_DATABASE_URL")
    if not url:
        p.error("set DEV_DATABASE_URL to a PostgreSQL login that may create databases")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    name, folder = f"cfdev_{secrets.token_hex(4)}", tempfile.TemporaryDirectory(prefix="clipforge-dev-")
    outbox, processes = Path(os.environ.get("DEV_OUTBOX") or Path(folder.name) / "outbox"), []
    storage_port = a.port + 1
    storage_server(storage_port)
    platform_double.w.shop = f"http://localhost:{a.port}"
    platform_double.serve(a.port + 2)  # nobody posts to a real account by trying things out
    os.environ |= {
        "DATABASE_URL": database(url, name, secrets.token_hex(16)),
        "PUBLIC_URL": f"http://localhost:{a.public_port or a.port}",
        "MAIL_URL": f"file://{outbox}", "MAIL_FROM": "ClipForge <no-reply@localhost>", "PASSWORD_BREACH_CHECK": "0",
        "NOTICE_DELAY_S": "2", "VIDEO_LINKS": "1",
        "CREDENTIAL_KEYS": f"dev:{base64.b64encode(secrets.token_bytes(32)).decode()}",
        "STORAGE_ENDPOINT": f"http://localhost:{storage_port}", "STORAGE_REGION": "us-east-1",
        "STORAGE_BUCKET": "clipforge-dev", "STORAGE_ACCESS_KEY": "dev", "STORAGE_SECRET_KEY": "devdevdev",
        **platform_double.SETTINGS, **platform_double.RAZORPAY, **platform_double.SELLER,
        "PLATFORMS_TEST_URL": f"http://localhost:{a.port + 2}",
        "WORK_DIR": f"{folder.name}/work", "DATA_DIR": f"{folder.name}/data", "PYTHONPATH": str(ROOT)}
    owner = make_url(url).set(database=name).render_as_string(hide_password=False)
    outbox.mkdir(parents=True, exist_ok=True)
    (outbox / "admin.env").write_text(f"export MIGRATION_DATABASE_URL='{owner}' CREDENTIAL_KEYS='{os.environ['CREDENTIAL_KEYS']}'\n")
    print(f"To open {os.environ['PUBLIC_URL']}/admin, register and run:  . {outbox / 'admin.env'}; "
          "python scripts/make_admin.py <your email>", flush=True)
    try:
        boto3.client("s3", endpoint_url=os.environ["STORAGE_ENDPOINT"], region_name="us-east-1",
                     aws_access_key_id="dev", aws_secret_access_key="devdevdev").create_bucket(Bucket="clipforge-dev")
        subprocess.run([sys.executable, "-m", "app.core.storage"], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        api = [sys.executable, "-m", "uvicorn", "app.hosted:create_app", "--factory", "--port", str(a.port),
               "--no-access-log"]
        processes.append(subprocess.Popen(api, cwd=ROOT))
        if not a.no_worker:
            processes.append(subprocess.Popen([sys.executable, "-m", "app.modules.production.worker"], cwd=ROOT))
            processes.append(subprocess.Popen([sys.executable, "-m", "app.modules.production.worker", "--live"], cwd=ROOT))
        processes.append(subprocess.Popen([sys.executable, "-m", "app.courier"], cwd=ROOT))
        print(f"ClipForge for agencies: {os.environ['PUBLIC_URL']}   (Ctrl+C stops it)", flush=True)
        seen: set[Path] = set()
        while all(x.poll() is None for x in processes):
            show_mails(outbox, seen)
            time.sleep(0.5)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for x in processes:
            x.terminate()
        for x in processes:
            try:
                x.wait(timeout=20)
            except subprocess.TimeoutExpired:
                x.kill()
        drop(url, name)
        folder.cleanup()


if __name__ == "__main__":
    sys.exit(main())
