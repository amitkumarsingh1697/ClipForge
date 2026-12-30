from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Request, Response

from app.core.errors import ApiError
from app.core.mail import send_later
from app.core.web_app import session_cookie
from app.modules.identity import schemas, service
from app.modules.identity.deps import From, SignedInUser, clear_cookie, set_cookie

router = APIRouter(tags=["identity"])
CHECK_INBOX = "Check your email. If nothing arrives in a few minutes, look in spam or try again."


def _send(tasks: BackgroundTasks, mail: service.Mail | None) -> None:
    """After the answer is out, so its speed doesn't reveal whether an email was sent."""
    if mail:
        tasks.add_task(send_later, mail.to, mail.subject, mail.body)


def _signed_in(response: Response, sign_in: service.SignIn) -> schemas.SignedIn:
    set_cookie(response, sign_in.token)
    return schemas.SignedIn(user=schemas.UserOut.model_validate(sign_in.user),
                            csrf_token=service.csrf_token(sign_in.token))


@router.post("/auth/register", status_code=202)
def register(body: schemas.Register, visitor: From, tasks: BackgroundTasks) -> schemas.Message:
    _send(tasks, service.register(body.email, body.name, body.password, visitor))
    return schemas.Message(message=CHECK_INBOX)


@router.post("/auth/verify-email")
def verify_email(body: schemas.VerifyEmail, visitor: From, response: Response) -> schemas.SignedIn:
    return _signed_in(response, service.verify_email(body.token, body.password, visitor))


@router.post("/auth/login")
def login(body: schemas.Login, visitor: From, response: Response, tasks: BackgroundTasks) -> schemas.SignedIn:
    sign_in, mail = service.login(body.email, body.password, visitor)
    if sign_in is None:
        # Raising would drop the background task, and only someone with the right password gets here
        send_later(mail.to, mail.subject, mail.body)
        raise ApiError(403, "email_not_confirmed", f"Confirm your email first. We sent a new link. {CHECK_INBOX}")
    return _signed_in(response, sign_in)


@router.post("/auth/logout", status_code=204)
def logout(who: SignedInUser, response: Response) -> None:
    service.end_session(who, who.session_id)
    clear_cookie(response)


@router.post("/auth/password/forgot", status_code=202)
def forgot_password(body: schemas.ForgotPassword, visitor: From, tasks: BackgroundTasks) -> schemas.Message:
    _send(tasks, service.forgot_password(body.email, visitor))
    return schemas.Message(message=f"If this email has an account, we sent it a link. {CHECK_INBOX}")


@router.post("/auth/password/reset")
def reset_password(body: schemas.ResetPassword, visitor: From, tasks: BackgroundTasks) -> schemas.Message:
    _send(tasks, service.reset_password(body.token, body.password, visitor))
    return schemas.Message(message="Your password was changed. Sign in with the new one.")


@router.get("/me")
def me(who: SignedInUser, request: Request) -> schemas.SignedIn:
    return schemas.SignedIn(user=schemas.UserOut.model_validate(who.user),
                            csrf_token=service.csrf_token(request.cookies[session_cookie()]))


@router.post("/me/password")
def change_password(body: schemas.ChangePassword, who: SignedInUser, visitor: From, response: Response,
                    tasks: BackgroundTasks) -> schemas.SignedIn:
    sign_in, mail = service.change_password(who, body.current_password, body.new_password, visitor)
    _send(tasks, mail)
    return _signed_in(response, sign_in)


@router.get("/me/sessions")
def list_sessions(who: SignedInUser) -> schemas.SessionList:
    return schemas.SessionList(items=[
        schemas.SessionOut(id=s.id, ip=str(s.ip) if s.ip else None, user_agent=s.user_agent, created_at=s.created_at,
                           last_seen_at=s.last_seen_at, current=s.id == who.session_id)
        for s in service.sessions(who)])


@router.delete("/me/sessions", status_code=204)
def end_other_sessions(who: SignedInUser) -> None:
    service.end_other_sessions(who)


@router.delete("/me/sessions/{session_id}", status_code=204)
def end_session(session_id: uuid.UUID, who: SignedInUser) -> None:
    service.end_session(who, session_id)
