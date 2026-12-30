"""The hosted edition: its API and the web app in web/. Start it with:  uvicorn app.hosted:create_app --factory

The local edition is app/main.py and does not use this file.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, FastAPI, Request
from botocore.exceptions import BotoCoreError
from fastapi.exceptions import RequestValidationError
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.config import get_settings
from app.core.crypto import master_keys
from app.core.db import get_engine
from app.core.errors import ApiError
from app.core.http_security import ApiSecurity
from app.core.running import system_problems
from app.core.storage import configured
from app.core.traffic import Traffic
from app.core.web_app import add_pages
from app.engine.context import require_context
from app.modules import all_models  # noqa: F401  SQLAlchemy needs every table that another one refers to
from app.modules.ai_gateway.routes import router as ai
from app.modules.analytics.routes import router as analytics
from app.modules.audit.routes import router as audit
from app.modules.billing.routes import router as usage
from app.modules.brands.routes import router as brands
from app.modules.campaigns.routes import router as campaigns
from app.modules.clients.routes import router as clients
from app.modules.content.routes import router as content
from app.modules.identity.routes import router as identity
from app.modules.leaving.routes import router as leaving
from app.modules.notifications.routes import router as notifications
from app.modules.platform.routes import router as platform
from app.modules.posts.routes import router as posts
from app.modules.production.routes import router as jobs
from app.modules.reports.routes import router as reports
from app.modules.review.portal_routes import router as portal
from app.modules.review.routes import router as review
from app.modules.drive.routes import router as drive
from app.modules.site.routes import router as site
from app.modules.social.routes import router as social
from app.modules.templates.routes import router as templates
from app.modules.texts.routes import router as texts
from app.modules.uploads.routes import router as uploads
from app.modules.workspaces.routes import router as workspaces
from app.utils.errors import HTTP_CODES
from app.utils.logs import setup_logging
from app.utils.request_context import RequestContext, error_body

log = logging.getLogger(__name__)


async def _api_error(_: Request, e: ApiError) -> JSONResponse:
    extra = {"fields": e.fields} if e.fields else {}
    return JSONResponse(error_body(e.code, e.message, **extra), status_code=e.status, headers=e.headers)


async def _http_error(_: Request, e: HTTPException) -> JSONResponse:
    return JSONResponse(error_body(HTTP_CODES.get(e.status_code, "error"), e.detail), status_code=e.status_code,
                        headers=e.headers)


async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
    # What was sent is left out: it can be a password
    fields = {".".join(str(x) for x in p["loc"][1:]) or "body": p["msg"] for p in e.errors()}
    return JSONResponse(error_body("invalid", "Some of the values are not valid.", fields=fields), status_code=422)


async def _away(_: Request, e: Exception) -> JSONResponse:
    """The database or the storage can't be reached, or is too busy. Nothing is broken, so trying again helps."""
    log.error("not available: %s: %s", type(e).__name__, str(e).partition("\n")[0][:300])
    return JSONResponse(error_body("unavailable", "ClipForge is not available for a moment. Please try again."), status_code=503,
                        headers={"Retry-After": "5"})


def health() -> dict[str, str]:
    with get_engine().connect() as c:
        c.execute(text("SELECT 1"))
    return {"status": "ok"}


def working() -> JSONResponse:
    """For an uptime service that writes to whoever runs this: are videos made and posts sent? 503 when not."""
    problems = system_problems()
    return JSONResponse({"status": "problem" if problems else "ok", "problems": problems}, status_code=503 if problems else 200)


def add_api(app: FastAPI) -> None:
    api = APIRouter(prefix="/api/v1")
    for router in (identity, workspaces, clients, brands, campaigns, templates, uploads, content, texts, review, portal, social, drive, posts, reports, analytics,
                   notifications, jobs, ai, usage, audit, leaving, site, platform):
        api.include_router(router)
    app.include_router(api)


def create_app() -> FastAPI:
    require_context()  # the engine can't fall back to the local edition's shared files in this process
    s = get_settings()
    master_keys()  # a malformed key stops the start, not somebody's request
    setup_logging(s.log_format)
    get_engine()  # refuses to start without a database or with a login that could bypass tenant isolation
    if not (s.mail_url and s.mail_from):
        log.warning("MAIL_URL and MAIL_FROM are not set: nobody can register or reset a password")
    if not configured():
        log.warning("STORAGE_* is not set: nobody can upload a video")
    app = FastAPI(title="ClipForge", docs_url=None, redoc_url=None, openapi_url=None)
    add_api(app)
    app.add_api_route("/health", health)
    app.add_api_route("/health/work", working)
    add_pages(app)
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _invalid)
    for problem in (OperationalError, PoolTimeout, BotoCoreError):
        app.add_exception_handler(problem, _away)
    app.add_middleware(Traffic)
    app.add_middleware(ApiSecurity)
    app.add_middleware(RequestContext)
    return app
