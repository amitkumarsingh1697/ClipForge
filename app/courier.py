"""Sends what leaves the house:  python -m app.courier

Emails, posts on the clients' accounts, questions about how those are doing, and payments. Apart from the workers, because one of
those is busy with a single video for minutes, and this has to be on time. One is enough. Two can run at the same time.
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
from collections.abc import Callable

from app.config import get_settings
from app.core.running import report_running
from app.core.tenancy import workspaces_from
from app.modules import all_models  # noqa: F401  SQLAlchemy needs every table that another one refers to
from app.modules.analytics import collect, learn
from app.modules.billing import subscriptions
from app.modules.identity import service as identity
from app.modules.leaving import export
from app.modules.leaving import service as leaving
from app.modules.notifications import service as notifications
from app.modules.posts import service as posts
from app.modules.reports import schedules
from app.modules.reports import service as reports
from app.modules.social import service as social
from app.utils.logs import setup_logging

log = logging.getLogger(__name__)
POLL_S, HOUSEKEEPING_S, LEARNING_S, CLOCK_S = 2.0, 3600.0, 600.0, 30.0
PUBLISHERS = 3  # uploads take a while, and wait mostly for the network


def repeat(stopping: threading.Event, what: Callable[[], object], pause: float = POLL_S) -> None:
    while not stopping.is_set():
        try:
            what()
        except Exception:  # the database is away
            log.exception("courier problem; trying again")
            stopping.wait(5)
        stopping.wait(pause)


def make_reports() -> None:
    schedules.make_due()
    reports.fill_due()
    schedules.mail_due()


def run(stopping: threading.Event) -> None:
    s = get_settings()
    mail = bool(s.mail_url and s.mail_from and s.public_url)
    if not mail:
        log.warning("MAIL_URL, MAIL_FROM and PUBLIC_URL are not all set: notifications are only shown in the app")
    cleaned = float("-inf")
    others = [threading.Thread(target=repeat, args=(stopping, lambda: posts.publish_due(stopping)), name=f"publisher-{i}")
              for i in range(PUBLISHERS)]
    others.append(threading.Thread(target=repeat, args=(stopping, make_reports), name="reports"))
    others.append(threading.Thread(target=repeat, args=(stopping, lambda: collect.ask_due(stopping)), name="numbers"))
    others.append(threading.Thread(target=repeat, args=(stopping, learn.learn_due, LEARNING_S), name="learning"))
    others.append(threading.Thread(target=repeat, args=(stopping, subscriptions.sync_due), name="payments"))
    others.append(threading.Thread(target=repeat, args=(stopping, subscriptions.follow_the_clock, CLOCK_S), name="plans"))
    others.append(threading.Thread(target=repeat, args=(stopping, lambda: export.make_due(stopping)), name="exports"))
    for t in others:
        t.start()
    others.append(report_running(f"{socket.gethostname()}-{os.getpid()}", "courier", stopping))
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
                collect.forget_unconfirmed()
                leaving.erase_due()
                identity.forget_old()
        except Exception:  # the database is away
            log.exception("courier problem; trying again")
            stopping.wait(5)
        stopping.wait(POLL_S)
    for t in others:
        t.join()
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
