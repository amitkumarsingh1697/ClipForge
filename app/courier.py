"""Sends what leaves the house:  python -m app.courier

Emails, and posts on the clients' accounts. Apart from the workers, because one of those is busy with a single video for
minutes, and this has to be on time. One is enough. Two can run at the same time.
"""
from __future__ import annotations

import logging
import signal
import threading
import time

from app.config import get_settings
from app.core.tenancy import workspaces_from
from app.modules import all_models  # noqa: F401  SQLAlchemy needs every table that another one refers to
from app.modules.notifications import service as notifications
from app.modules.posts import service as posts
from app.modules.social import service as social
from app.utils.logs import setup_logging

log = logging.getLogger(__name__)
POLL_S, HOUSEKEEPING_S = 2.0, 3600.0
PUBLISHERS = 3  # uploads take a while, and wait mostly for the network


def publish(stopping: threading.Event) -> None:
    while not stopping.is_set():
        try:
            posts.publish_due(stopping)
        except Exception:  # the database is away
            log.exception("publishing problem; trying again")
            stopping.wait(5)
        stopping.wait(POLL_S)


def run(stopping: threading.Event) -> None:
    s = get_settings()
    mail = bool(s.mail_url and s.mail_from and s.public_url)
    if not mail:
        log.warning("MAIL_URL, MAIL_FROM and PUBLIC_URL are not all set: notifications are only shown in the app")
    cleaned = float("-inf")
    publishers = [threading.Thread(target=publish, args=(stopping,), name=f"publisher-{i}") for i in range(PUBLISHERS)]
    for p in publishers:
        p.start()
    log.info("the courier is ready")
    while not stopping.is_set():
        try:
            if mail:
                notifications.send_due()
            social.check_due()
            if time.monotonic() - cleaned > HOUSEKEEPING_S:
                cleaned = time.monotonic()
                notifications.forget_old()
                social.forget_old()
        except Exception:  # the database is away
            log.exception("courier problem; trying again")
            stopping.wait(5)
        stopping.wait(POLL_S)
    for p in publishers:
        p.join()
    log.info("the courier stopped")


def main() -> None:
    setup_logging(get_settings().log_format)
    workspaces_from("system_orgs_with_due_emails")  # stops the start when the database login is missing or unsafe
    stopping = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())
    run(stopping)


if __name__ == "__main__":
    main()
