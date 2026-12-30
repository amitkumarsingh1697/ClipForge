from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Password = Annotated[str, Field(max_length=1000)]  # the real rules are in app/core/passwords.py
Token = Annotated[str, Field(min_length=20, max_length=200)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]*$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Register(Input):
    email: EmailStr
    name: Name
    password: Password
    accept_terms: Literal[True]


class Login(Input):
    email: EmailStr
    password: Password


class VerifyEmail(Input):
    token: Token
    password: Password


class ForgotPassword(Input):
    email: EmailStr


class ResetPassword(Input):
    token: Token
    password: Password


class ChangePassword(Input):
    current_password: Password
    new_password: Password


class Message(BaseModel):
    message: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    name: str


class SignedIn(BaseModel):
    user: UserOut
    csrf_token: str


class SessionOut(BaseModel):
    id: uuid.UUID
    ip: str | None
    user_agent: str | None
    created_at: datetime
    last_seen_at: datetime
    current: bool


class SessionList(BaseModel):
    items: list[SessionOut]
