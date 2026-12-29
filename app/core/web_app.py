"""Serves the built web app (web/dist) next to the API, so that both have one address and the cookie stays simple."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse

DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
log = logging.getLogger(__name__)


def add_pages(app: FastAPI, dist: Path = DIST) -> None:
    """Call it after the API's routes: every other address belongs to the web app, which has its own pages."""
    dist = dist.resolve()
    index = dist / "index.html"
    others = {name: dist / f"{name}.html" for name in ("portal", "report", "drive")}  # pages of their own
    others |= dict.fromkeys(("terms", "privacy"), dist / "site.html")
    if not index.is_file():
        log.warning("the web app is not built, so only the API is served. Run: cd web && npm ci && npm run build")
        return

    def page(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "This address doesn't exist.")
        file = (dist / path).resolve()
        if path and file.is_relative_to(dist) and file.is_file():
            # The names under assets/ contain a hash of the content
            forever = path.startswith("assets/")
            return FileResponse(file, headers={
                "Cache-Control": "public, max-age=31536000, immutable" if forever else "no-cache"})
        if path.startswith("assets/"):  # a file of an older version. The page then reloads itself
            raise HTTPException(404, "This file doesn't exist any more.")
        return FileResponse(others.get(path, index), headers={"Cache-Control": "no-cache"})

    app.add_api_route("/{path:path}", page, methods=["GET", "HEAD"], include_in_schema=False)
