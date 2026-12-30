"""Accounts: register, confirm the email, sign in, reset the password, manage sessions.

Two rules shape this file:
  * An answer never tells whether an email has an account. Only the mailbox owner learns that, by email.
  * Anyone can register someone else's address. So confirming needs the password as well as the emailed link: a person
    who clicks a link they did not ask for can't activate a password that a stranger chose.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import secrets
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import rate_limit
from app.core.db import global_session
from app.core.errors import ApiError
from app.core.mail import require_mail
from app.core.running import switched_on
from app.core.passwords import check_new_password, hash_password, needs_rehash, verify_password
from app.modules.identity.models import User, UserSession, UserToken

log = logging.getLogger(__name__)

SESSION_MAX = timedelta(days=30)
SESSION_IDLE = timedelta(days=7)
SEEN_EVERY = timedelta(minutes=5)
UNCONFIRMED = timedelta(days=7)
VERIFY_FOR, RESET_FOR = timedelta(hours=24), timedelta(hours=1)
MINUTE, HOUR = 60, 3600


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    body: str


@dataclass(frozen=True)
class Visitor:
    ip: str | None
    user_agent: str | None


@dataclass(frozen=True)
class SignIn:
    user: User
    token: str  # goes into the cookie and nowhere else


@dataclass(frozen=True)
class Identity:
    """Who is making a request."""
    user: User
    session_id: uuid.UUID


def _now() -> datetime:
    return datetime.now(UTC)


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def csrf_token(session_token: str) -> str:
    """Bound to the session, so nothing extra has to be stored, and knowing it does not reveal the cookie."""
    return hmac.new(session_token.encode(), b"csrf", hashlib.sha256).hexdigest()


def _link(page: str, token: str) -> str:
    # After the '#', so the secret never reaches a server log or another site's Referer
    return f"{get_settings().public_url.rstrip('/')}/{page}#token={token}"


def _new_token(s: Session, user: User, purpose: str, lasts: timedelta) -> str:
    """Only the newest link works."""
    s.execute(delete(UserToken).where(UserToken.user_id == user.id, UserToken.purpose == purpose))
    token = secrets.token_urlsafe(32)
    s.add(UserToken(user_id=user.id, purpose=purpose, token_hash=_hash(token), expires_at=_now() + lasts))
    return token


def _find_token(s: Session, token: str, purpose: str) -> tuple[UserToken, User]:
    """Locks the account first, as everything here does, so two requests can't both use the link or block each other."""
    live = (UserToken.token_hash == _hash(token), UserToken.purpose == purpose, UserToken.used_at.is_(None),
            UserToken.expires_at > _now())
    user = s.scalar(select(User).where(User.id == select(UserToken.user_id).where(*live).scalar_subquery(),
                                       User.disabled_at.is_(None)).with_for_update())
    row = s.scalar(select(UserToken).where(*live)) if user else None
    if row is None:
        raise ApiError(400, "link_expired", "This link has expired or was already used. Ask for a new one.")
    return row, user


def _verify_mail(s: Session, user: User) -> Mail:
    link = _link("verify-email", _new_token(s, user, "verify_email", VERIFY_FOR))
    return Mail(user.email, "Confirm your email for ClipForge",
                f"Open this link and enter your password to finish creating your account:\n\n{link}\n\n"
                "It works once, for 24 hours. If you did not ask for this, ignore this email.\n")


def _start_session(s: Session, user: User, visitor: Visitor) -> SignIn:
    s.execute(delete(UserSession).where(UserSession.user_id == user.id, or_(
        UserSession.expires_at < _now(), UserSession.revoked_at.is_not(None),
        UserSession.last_seen_at < _now() - SESSION_IDLE)))
    try:
        ip = str(ipaddress.ip_address(visitor.ip or ""))
    except ValueError:
        ip = None
    token = secrets.token_urlsafe(32)
    s.add(UserSession(user_id=user.id, token_hash=_hash(token), ip=ip, user_agent=(visitor.user_agent or "")[:300],
                      expires_at=_now() + SESSION_MAX))
    return SignIn(user, token)


def _revoke_sessions(s: Session, user_id: uuid.UUID, keep: uuid.UUID | None = None) -> None:
    q = update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    s.execute((q.where(UserSession.id != keep) if keep else q).values(revoked_at=_now()))


def _limit_mail(email: str, visitor: Visitor) -> None:
    rate_limit.hit("mail-ip", rate_limit.network(visitor.ip), 20, HOUR)
    rate_limit.hit("mail-to", email, 5, HOUR)


# ---------------------------------------------------------------- register and confirm
def register(email: str, name: str, password: str, visitor: Visitor) -> Mail:
    """The page asked them to accept the terms. Which ones is kept with the account."""
    require_mail()
    if not switched_on("registration"):
        raise ApiError(403, "registration_closed", "New accounts can't be made at the moment. Please try again later.")
    _limit_mail(email, visitor)
    check_new_password(password, email)
    hashed = hash_password(password)
    with global_session() as s:
        s.execute(insert(User).values(email=email, name=name, password_hash=hashed)
                  .on_conflict_do_nothing(index_elements=[User.email]))
        user = s.scalars(select(User).where(User.email == email).with_for_update()).one()
        if user.email_verified_at or user.disabled_at:
            return Mail(user.email, "You already have a ClipForge account",
                        "Someone, probably you, tried to create a ClipForge account with this email. You already have "
                        f"one. Sign in, or choose a new password, at {get_settings().public_url}\n\n"
                        "If this was not you, you can ignore this email. Nothing has changed.\n")
        user.name, user.password_hash, user.updated_at = name, hashed, _now()
        user.terms_version, user.terms_accepted_at = get_settings().terms_version or "draft", _now()
        return _verify_mail(s, user)


def verify_email(token: str, password: str, visitor: Visitor) -> SignIn:
    rate_limit.hit("verify-ip", rate_limit.network(visitor.ip), 30, 15 * MINUTE)
    rate_limit.hit("verify-link", token, 10, HOUR)
    with global_session() as s:
        row, user = _find_token(s, token, "verify_email")
        if not verify_password(user.password_hash, password):
            raise ApiError(400, "wrong_password", "This is not the password chosen when the account was created. "
                                                  "You can choose a new one with \"Forgot password\".")
        row.used_at = user.email_verified_at = _now()
        log.info("email confirmed for user %s", user.id)
        return _start_session(s, user, visitor)


# ---------------------------------------------------------------- sign in and out
def login(email: str, password: str, visitor: Visitor) -> tuple[SignIn | None, Mail | None]:
    """A sign-in, or the confirmation email to send first."""
    where = rate_limit.network(visitor.ip)
    rate_limit.hit("login-ip", where, 50, 15 * MINUTE)
    rate_limit.hit("login-user-ip", f"{email} {where}", 10, 15 * MINUTE)
    rate_limit.hit("login-user", email, 100, HOUR)  # guessing from many addresses at once
    with global_session() as s:
        user = s.scalar(select(User).where(User.email == email))
    if not verify_password(user.password_hash if user else None, password) or user.disabled_at:
        log.info("sign-in refused for %s", user.id if user else "an unknown email")
        raise ApiError(401, "wrong_login", "The email or password is not right.")
    if not user.email_verified_at:
        require_mail()
        _limit_mail(email, visitor)
    rehashed = hash_password(password) if needs_rehash(user.password_hash) else None
    checked = user.password_hash
    with global_session() as s:
        # Read again under a lock: the password may have been reset while the old one was being checked
        user = s.scalar(select(User).where(User.id == user.id, User.password_hash == checked,
                                           User.disabled_at.is_(None)).with_for_update())
        if user is None:
            raise ApiError(401, "wrong_login", "The email or password is not right.")
        if rehashed:
            user.password_hash = rehashed
        if not user.email_verified_at:
            return None, _verify_mail(s, user)
        signed_in = _start_session(s, user, visitor)
    rate_limit.clear("login-user-ip", f"{email} {where}")
    log.info("user %s signed in", user.id)
    return signed_in, None


def identify(session_token: str) -> Identity | None:
    now = _now()
    with global_session() as s:
        row = s.execute(select(UserSession, User).join(User, User.id == UserSession.user_id).where(
            UserSession.token_hash == _hash(session_token), UserSession.revoked_at.is_(None),
            UserSession.expires_at > now, UserSession.last_seen_at > now - SESSION_IDLE,
            User.disabled_at.is_(None))).one_or_none()
        if row is None:
            return None
        session, user = row
        if session.last_seen_at < now - SEEN_EVERY:
            s.execute(update(UserSession).where(UserSession.id == session.id).values(last_seen_at=now)
                      .execution_options(synchronize_session=False))
        return Identity(user, session.id)


def people(user_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, User]:
    """Names and emails for the members of a workspace. Other modules must not read the users table themselves."""
    with global_session() as s:
        return {u.id: u for u in s.scalars(select(User).where(User.id.in_(set(user_ids))))}


def find_by_email(email: str) -> User | None:
    with global_session() as s:
        return s.scalar(select(User).where(User.email == email))


def sessions(who: Identity) -> list[UserSession]:
    with global_session() as s:
        return list(s.scalars(select(UserSession).where(
            UserSession.user_id == who.user.id, UserSession.revoked_at.is_(None), UserSession.expires_at > _now(),
            UserSession.last_seen_at > _now() - SESSION_IDLE).order_by(UserSession.last_seen_at.desc())))


def end_session(who: Identity, session_id: uuid.UUID) -> None:
    with global_session() as s:
        ended = s.scalar(update(UserSession).where(
            UserSession.id == session_id, UserSession.user_id == who.user.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=_now()).returning(UserSession.id))
    if ended is None:
        raise ApiError(404, "not_found", "This session was not found.")


def end_other_sessions(who: Identity) -> None:
    with global_session() as s:
        _revoke_sessions(s, who.user.id, keep=who.session_id)


# ---------------------------------------------------------------- passwords
def _changed_mail(user: User) -> Mail:
    return Mail(user.email, "Your ClipForge password was changed",
                "Your password was just changed, and other devices were signed out.\n\nIf this was not you, choose a "
                f"new password right away with \"Forgot password\" at {get_settings().public_url}\n")


def forgot_password(email: str, visitor: Visitor) -> Mail | None:
    require_mail()
    _limit_mail(email, visitor)
    with global_session() as s:
        user = s.scalar(select(User).where(User.email == email, User.disabled_at.is_(None)).with_for_update())
        if user is None:
            return None
        link = _link("reset-password", _new_token(s, user, "reset_password", RESET_FOR))
        return Mail(user.email, "Choose a new ClipForge password",
                    f"Open this link to choose a new password:\n\n{link}\n\nIt works once, for one hour. If you did "
                    "not ask for this, ignore this email. Your password stays the same.\n")


def reset_password(token: str, password: str, visitor: Visitor) -> Mail:
    """Signs out every device. The person then signs in with the new password."""
    rate_limit.hit("reset-ip", rate_limit.network(visitor.ip), 30, 15 * MINUTE)
    with global_session() as s:
        _, user = _find_token(s, token, "reset_password")
    check_new_password(password, user.email)
    hashed = hash_password(password)
    with global_session() as s:
        row, user = _find_token(s, token, "reset_password")
        row.used_at = user.updated_at = _now()
        user.password_hash = hashed
        user.email_verified_at = user.email_verified_at or _now()  # the link proves the mailbox is theirs
        s.execute(delete(UserToken).where(UserToken.user_id == user.id, UserToken.purpose == "verify_email"))
        _revoke_sessions(s, user.id)
        log.info("password reset for user %s", user.id)
        return _changed_mail(user)


def change_password(who: Identity, current: str, new: str, visitor: Visitor) -> tuple[SignIn, Mail]:
    """Signs out every device and gives this one a fresh session."""
    rate_limit.hit("change-password", str(who.user.id), 10, 15 * MINUTE)
    if not verify_password(who.user.password_hash, current):
        raise ApiError(400, "wrong_password", "The current password is not right.",
                       fields={"current_password": "The current password is not right."})
    check_new_password(new, who.user.email)
    hashed = hash_password(new)
    with global_session() as s:
        user = s.scalar(select(User).where(User.id == who.user.id, User.password_hash == who.user.password_hash)
                        .with_for_update())
        if user is None:
            raise ApiError(409, "wrong_state", "The password was changed somewhere else. Sign in again.")
        user.password_hash, user.updated_at = hashed, _now()
        s.execute(delete(UserToken).where(UserToken.user_id == user.id))
        _revoke_sessions(s, user.id)
        log.info("password changed by user %s", user.id)
        return _start_session(s, user, visitor), _changed_mail(user)


def check_password(who: Identity, password: str) -> None:
    """Before something that can't be undone, or not for long."""
    rate_limit.hit("check-password", str(who.user.id), 10, 15 * MINUTE)
    if not verify_password(who.user.password_hash, password):
        raise ApiError(400, "wrong_password", "The password is not right.", fields={"password": "The password is not right."})


def erase(who: Identity) -> Mail:
    with global_session() as s:
        s.execute(delete(User).where(User.id == who.user.id))
    log.info("account %s deleted", who.user.id)
    return Mail(who.user.email, "Your ClipForge account was deleted",
                "Your account, your sign-ins and your settings are erased. What you made in the workspaces of others stays there, and "
                "their activity logs still name you.\n\nIf this was not you, write to us at once.\n")


def forget_old() -> None:
    """Accounts whose address was never confirmed (anybody can type somebody else's), and sessions and links that ended."""
    now = _now()
    with global_session() as s:
        s.execute(delete(User).where(User.email_verified_at.is_(None), User.disabled_at.is_(None), User.updated_at < now - UNCONFIRMED))
        s.execute(delete(UserSession).where(or_(UserSession.expires_at < now, UserSession.revoked_at < now - UNCONFIRMED,
                                                UserSession.last_seen_at < now - SESSION_IDLE)))
        s.execute(delete(UserToken).where(UserToken.expires_at < now))


def take_trial(user_id: uuid.UUID) -> bool:
    """True once for each person."""
    with global_session() as s:
        return s.execute(update(User).where(User.id == user_id, User.trial_used_at.is_(None))
                         .values(trial_used_at=func.now())).rowcount == 1
