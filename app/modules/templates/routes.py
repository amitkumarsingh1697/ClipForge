from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, StringConstraints

from app.core.context import Context
from app.modules.content.schemas import Options
from app.modules.templates import service
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input, Name

router = APIRouter(prefix="/orgs/{org_id}/templates", tags=["templates"])
See = Annotated[Context, Depends(require("sources.create"))]
Manage = Annotated[Context, Depends(require("brands.manage"))]
About = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[^\x00-\x1f]*$")]


class NewTemplate(Input):
    name: Name
    about: About = ""
    client_id: uuid.UUID | None = None  # left out: for all clients
    options: Options = Options()


class TemplateOut(BaseModel):
    id: str
    built_in: bool  # comes with ClipForge and can't be changed
    name: str
    about: str
    client_id: uuid.UUID | None
    options: Options


class TemplateList(BaseModel):
    items: list[TemplateOut]


def _out(row) -> TemplateOut:
    return TemplateOut(id=str(row.id), built_in=False, name=row.name, about=row.about, client_id=row.client_id,
                       options=Options(**row.options))


def _values(body: NewTemplate) -> dict:
    return body.model_dump(exclude={"options"}) | {"options": body.options.model_dump(exclude_none=True)}


@router.get("")
def list_templates(ctx: See, client_id: uuid.UUID | None = None) -> TemplateList:
    """The workspace's own first. With `client_id`, only those that a project of this client can start with."""
    own = [_out(t) for t in service.listing(ctx, client_id)]
    return TemplateList(items=own + [
        TemplateOut(id=key, built_in=True, name=name, about=about, client_id=None, options=Options(**options))
        for key, (name, about, options) in service.BUILT_IN.items()])


@router.post("", status_code=201)
def create_template(body: NewTemplate, ctx: Manage) -> TemplateOut:
    return _out(service.save(ctx, None, _values(body)))


@router.put("/{template_id}")
def change_template(template_id: uuid.UUID, body: NewTemplate, ctx: Manage) -> TemplateOut:
    return _out(service.save(ctx, template_id, _values(body)))


@router.delete("/{template_id}", status_code=204)
def delete_template(template_id: uuid.UUID, ctx: Manage) -> None:
    service.delete(ctx, template_id)
