from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.modules.workspaces.schemas import Input, Name

Color = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[^\x00-\x1f]*$")]
Format = Literal["vertical", "portrait", "square", "landscape"]
CaptionStyle = Literal["pop", "box", "classic", "minimal", "none"]
Ranking = Literal["engagement", "entertainment", "gaming", "educational", "storytelling", "thought_leadership", "promotional",
                  "podcast", "interview"]  # app.services.scoring.STRATEGIES


class Colors(Input):
    """Left out: the look of the local edition."""
    highlight: Color | None = None  # the spoken word, the word on the cover, the progress bar
    keyword: Color | None = None
    hook_text: Color | None = None
    hook_background: Color | None = None


class CaptionLook(Input):
    """Left out: the look of the local edition."""
    font: Literal["montserrat", "poppins", "anton", "bebas_neue", "archivo_black", "oswald", "bangers", "own"] | None = None
    position: Literal["lower", "middle", "top"] | None = None  # lower: just above the buttons of the apps
    size: Literal["small", "normal", "large"] | None = None
    capitals: bool | None = None
    words: Annotated[int, Field(ge=1, le=6)] | None = None  # shown together
    color: Color | None = None


class Kit(Input):
    """Only what the engine really uses."""
    colors: Colors = Colors()
    caption_style: CaptionStyle | None = None
    captions: CaptionLook = CaptionLook()
    formats: Annotated[list[Format], Field(max_length=4)] = []
    ranking: Ranking | None = None  # what makes a moment good for this brand
    watermark: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40, pattern=r"^[^\x00-\x1f]*$")] = ""
    default_hashtags: Line = ""
    beat_volume: Annotated[float, Field(ge=0, le=1)] | None = None


class Voice(Input):
    """Given to the AI with every title, hook and description."""
    tone: Line = ""
    audience: Line = ""
    language: Line = ""
    industry: Line = ""
    prefer: Annotated[list[Line], Field(max_length=50)] = []  # words and names to use, as they are written
    avoid: Annotated[list[Line], Field(max_length=50)] = []
    rules: Annotated[list[Line], Field(max_length=20)] = []  # what the texts must or must not say
    cta: Line = ""  # ends the description of every clip, word for word


class NewBrand(Input):
    name: Name
    kit: Kit = Kit()
    voice: Voice = Voice()


class BrandPatch(Input):
    base_version: int  # the kit_version that was edited
    name: Name | None = None
    kit: Kit | None = None  # replaces the whole kit
    voice: Voice | None = None


class Preview(BaseModel):
    """`none`: nobody asked for a picture of the current kit yet. `url` can still show the one before."""
    status: Literal["none", "working", "ready", "failed"]
    url: str | None


class BrandOut(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    name: str
    kit: Kit
    voice: Voice
    kit_version: int
    logo_url: str | None
    font_name: str | None  # of the font that was uploaded for this brand
    preview: Preview
    updated_at: datetime


class BrandList(BaseModel):
    items: list[BrandOut]
