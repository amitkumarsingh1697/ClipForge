"""What anybody may know about this server: who runs it and what it costs. For the public pages."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.config import get_settings
from app.core.db import global_session
from app.core.running import switched_on
from app.modules.billing import invoices
from app.modules.billing.models import Plan
from app.modules.billing.provider import active
from app.modules.social.platforms import PROVIDERS

router = APIRouter(tags=["site"])


class PublicPlan(BaseModel):
    id: str
    name: str
    net: int  # paise a month
    total: int  # with tax
    limits: dict[str, float]


class Site(BaseModel):
    seller: str  # empty: not decided yet
    address: str
    email: str
    terms_version: str  # empty: the terms and the privacy page are drafts
    selling: bool  # false: payments are not set up, and everybody uses it for free
    open: bool  # new accounts can be made
    trial_days: int
    tax_percent: int
    plans: list[PublicPlan]
    platforms: list[str]  # the ones that are set up here


@router.get("/site")
def get_site() -> Site:
    c = get_settings()
    with global_session() as s:
        plans = list(s.scalars(select(Plan).where(Plan.active, Plan.price.is_not(None)).order_by(Plan.position)))
    return Site(seller=c.seller_name, address=c.seller_address, email=c.seller_email, terms_version=c.terms_version if c.seller_name else "",
                selling=active() is not None, open=switched_on("registration"), trial_days=c.trial_days, tax_percent=invoices.tax_percent(),
                plans=[PublicPlan(id=p.id, name=p.name, net=p.price, total=invoices.with_tax(p.price),
                                  limits={k: v for k, v in p.limits.items() if v is not None}) for p in plans],
                platforms=[x for p in PROVIDERS.values() if p.configured() for x in p.PLATFORMS])
