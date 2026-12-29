from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field, StringConstraints

from app.core.context import Context
from app.core.errors import ApiError
from app.modules.texts import service
from app.modules.workspaces.deps import require
from app.modules.workspaces.schemas import Input

router = APIRouter(prefix="/orgs/{org_id}", tags=["texts"])
See = Annotated[Context, Depends(require("sources.create", "review.internal"))]
Edit = Annotated[Context, Depends(require("clips.edit"))]
Approve = Annotated[Context, Depends(require("review.internal"))]
TextKind = Literal["linkedin", "x", "newsletter", "blog_outline", "quote_card", "ideas"]
Heading = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150, pattern=r"^[^\x00-\x1f]*$")]
Body = Annotated[str, StringConstraints(strip_whitespace=True, max_length=10_000, pattern=r"^[^\x00]*$")]


class NewText(Input):
    kind: TextKind
    title: Heading = ""  # on a quote card: who said it
    body: Body = ""  # left out: the AI writes it


class TextBase(Input):
    base_version: Annotated[int, Field(ge=1)]


class TextChange(TextBase):
    title: Heading = ""
    body: Annotated[Body, Field(min_length=1)]


class TextApproval(TextBase):
    approved: bool


class Ideas(BaseModel):
    hooks: list[str] = []
    titles: list[str] = []
    descriptions: list[str] = []


class TextOut(BaseModel):
    id: uuid.UUID
    clip_id: uuid.UUID
    kind: TextKind
    status: Literal["writing", "ready", "failed"]
    title: str
    body: str  # the posts of a thread are separated by a line with ---
    ideas: Ideas
    picture_url: str | None  # of a quote card. It works for ten minutes, like the next one
    download_url: str | None
    error: str | None
    notes: list[str]  # what to look at before it is published
    version: int
    approved_by: str | None
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TextList(BaseModel):
    items: list[TextOut]


def _out(ctx: Context, found: list) -> list[TextOut]:
    avoid = service.avoided(ctx, found[0].clip_id) if found else []  # they all belong to one clip
    same = ("id", "clip_id", "kind", "status", "title", "body", "error", "version", "approved_by", "approved_at", "created_at",
            "updated_at")
    return [TextOut(**{k: getattr(t, k) for k in same}, ideas=Ideas(**t.data), notes=service.notes(t, avoid),
                    picture_url=service.picture(t), download_url=service.picture(t, True)) for t in found]


@router.get("/clips/{clip_id}/texts")
def list_texts(clip_id: uuid.UUID, ctx: See) -> TextList:
    return TextList(items=_out(ctx, service.listing(ctx, clip_id)))


@router.post("/clips/{clip_id}/texts", status_code=201)
def create_text(clip_id: uuid.UUID, body: NewText, ctx: Edit) -> TextOut:
    """The AI writes from what is said in the clip. New ideas take the place of the earlier ones."""
    return _out(ctx, [service.create(ctx, clip_id, body.kind, body.title, body.body)])[0]


@router.put("/texts/{text_id}")
def change_text(text_id: uuid.UUID, body: TextChange, ctx: Edit) -> TextOut:
    """A change takes an approval back."""
    return _out(ctx, [service.change(ctx, text_id, body.base_version, body.title, body.body)])[0]


@router.post("/texts/{text_id}/rewrite")
def rewrite_text(text_id: uuid.UUID, body: TextBase, ctx: Edit) -> TextOut:
    return _out(ctx, [service.rewrite(ctx, text_id, body.base_version)])[0]


@router.put("/texts/{text_id}/approval")
def approve_text(text_id: uuid.UUID, body: TextApproval, ctx: Approve) -> TextOut:
    return _out(ctx, [service.approve(ctx, text_id, body.base_version, body.approved)])[0]


@router.delete("/texts/{text_id}", status_code=204)
def delete_text(text_id: uuid.UUID, ctx: Edit) -> None:
    service.delete(ctx, text_id)


@router.get("/texts/{text_id}/file", response_class=Response, responses={200: {"content": {"text/markdown": {}}}})
def get_text_file(text_id: uuid.UUID, ctx: See) -> Response:
    """The text as a Markdown file. The picture of a quote card has its own link."""
    row = service.get(ctx, text_id)
    if row.status != "ready" or not row.body:
        raise ApiError(404, "not_found", "This text is not finished.")
    text = (f"# {row.title}\n\n" if row.title and row.kind != "quote_card" else "") + row.body + "\n"
    name = f"{row.title or 'text'} ({row.kind.replace('_', ' ')}).md"
    return Response(text, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})
