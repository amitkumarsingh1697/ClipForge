"""Sends account emails over SMTP, which every email provider offers."""
from __future__ import annotations

import logging
import smtplib
import ssl
import uuid
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from pathlib import Path
from urllib.parse import SplitResult, unquote, urlsplit

from app.config import get_settings
from app.core.errors import ApiError

log = logging.getLogger(__name__)


class NotSent(Exception):
    """The email surely did not leave, so it can be tried again. After any other error nobody knows."""


def require_mail() -> None:
    """Call before promising an email, so that nobody waits for one that can't be sent."""
    s = get_settings()
    if not (s.mail_url and s.mail_from and s.public_url):
        log.error("email is not set up: MAIL_URL, MAIL_FROM and PUBLIC_URL are all needed")
        raise ApiError(503, "not_configured", "This server can't send email yet. Please contact its administrator.")


def send_mail(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.mail_from, to, subject
    msg["Date"] = formatdate()
    msg["Message-ID"] = make_msgid(domain=parseaddr(s.mail_from)[1].rpartition("@")[2] or None)
    msg.set_content(body)

    url = urlsplit(s.mail_url)
    if url.scheme == "file":
        folder = Path(unquote(url.path))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{uuid.uuid4().hex}.eml").write_bytes(msg.as_bytes())
        return
    if url.scheme not in ("smtps", "smtp+starttls"):
        raise ValueError("MAIL_URL must start with smtps://, smtp+starttls:// or file://")
    try:
        server = _connect(url)
    except (OSError, smtplib.SMTPException) as e:
        raise NotSent(type(e).__name__) from e
    with server:
        try:
            server.send_message(msg)
        except (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused, smtplib.SMTPNotSupportedError) as e:
            raise NotSent(type(e).__name__) from e  # the server answered no


def _connect(url: SplitResult) -> smtplib.SMTP:
    tls = ssl.create_default_context()
    if url.scheme == "smtps":
        server = smtplib.SMTP_SSL(url.hostname, url.port or 465, timeout=20, context=tls)
    else:
        server = smtplib.SMTP(url.hostname, url.port or 587, timeout=20)
    try:
        if url.scheme == "smtp+starttls":
            server.starttls(context=tls)
        if url.username:
            server.login(unquote(url.username), unquote(url.password or ""))
    except BaseException:
        server.close()
        raise
    return server


def send_later(to: str, subject: str, body: str) -> None:
    """For background tasks. The person can ask for the email again, so a failure is logged and not repeated."""
    try:
        send_mail(to, subject, body)
    except Exception:
        log.exception("could not send the email %r", subject)
