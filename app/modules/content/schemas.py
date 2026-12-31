from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.modules.brands.schemas import CaptionStyle, Format, Ranking
from app.modules.clients.routes import Person
from app.modules.workspaces.schemas import Input, Name, Output

Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^[^\x00]*$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]*$")]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80, pattern=r"^[^\x00-\x1f]*$")]
# The other stages are reached through reviews and publishing, not by hand
ManualStage = Literal["brief", "intake", "production", "archived"]
Stage = Literal["brief", "intake", "production", "internal_review", "client_review", "approved", "scheduled", "published",
                "archived"]


Brief = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^[^\x00-\x1f]*$")]
ReviewStatus = Literal["draft", "internal_review", "internal_approved", "client_review", "changes_requested", "approved", "rejected"]


Language = Literal["en", "hi", "bn", "mr", "ta", "te", "gu", "kn", "ml", "pa", "ur", "ar", "cs", "da", "de", "el", "es", "fi", "fr",
                   "he", "hu", "id", "it", "ms", "nl", "no", "pl", "pt", "ro", "ru", "sv", "sw", "tr", "uk", "vi"]  # app.services.subtitles.LANGUAGES


class Effects(Input):
    """What the editor may switch on or off. Left out: the engine's own choice."""
    captions: bool | None = None
    captions_language: Language | Literal["spoken"] | None = None  # translated by the AI, unless it is the spoken one
    caption_style: CaptionStyle | None = None
    progress_bar: bool | None = None
    jump_cuts: bool | None = None
    zoom: bool | None = None
    cover_intro: bool | None = None
    tease: bool | None = None
    replay: bool | None = None
    beat: bool | None = None


class Options(Effects):
    """How clips are made from a video. A source's own options win over its project's, and those over the brand's."""
    hook: bool | None = None
    spoken_language: Language | None = None  # left out: it is recognised
    brief: Brief | None = None  # for the AI: what the texts of these clips are for
    ranking: Ranking | None = None  # what makes a moment good
    formats: Annotated[list[Format], Field(min_length=1, max_length=4)] | None = None
    clips: Annotated[int, Field(ge=1, le=10)] | None = None
    clip_seconds: Annotated[int, Field(ge=15, le=300)] | None = None


# ---------------------------------------------------------------- projects
class NewProject(Input):
    brand_id: uuid.UUID  # it belongs to the brand's client
    name: Name
    stage: ManualStage = "production"
    due_at: datetime | None = None
    owner_id: uuid.UUID | None = None  # a member who works on this client
    campaign_id: uuid.UUID | None = None  # of the same client
    options: Options = Options()


class ProjectPatch(Input):
    name: Name | None = None
    stage: ManualStage | None = None
    due_at: datetime | None = None
    owner_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None
    options: Options | None = None


class ProjectOut(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    brand_id: uuid.UUID
    name: str
    stage: Stage
    due_at: datetime | None
    owner: Person | None
    campaign_id: uuid.UUID | None
    options: Options
    videos: int
    clips: int
    clips_ready: int
    created_at: datetime


class ProjectPage(BaseModel):
    items: list[ProjectOut]
    next_cursor: str | None


# ---------------------------------------------------------------- sources
class NewSource(Input):
    project_id: uuid.UUID
    upload_id: uuid.UUID
    title: Title | None = None
    options: Options = Options()


class LinksAllowed(BaseModel):
    allowed: bool  # false: whoever runs this server has not switched on videos from links


class NewLink(Input):
    project_id: uuid.UUID
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^https?://[^\s/@\\]+(/[^\s\x00-\x1f]*)?$")]
    title: Title | None = None
    options: Options = Options()


class NewStream(NewLink):
    pick_first: bool = True  # moments wait for a person instead of becoming clips at once
    live_transcript: bool = False  # write down what is said
    listen_for: Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=40)]],
                          Field(max_length=20)] = []  # words that mark a moment; needs the transcript


class Step(BaseModel):
    """One step of the work, as the engine reports it."""
    key: str
    label: str
    state: Literal["pending", "active", "done", "skipped", "failed", "warn"]
    detail: str | None = None
    pct: float | None = None


class Work(Output):
    """The newest job for it. With the id it can be stopped (POST /jobs/{id}/cancel) or tried again (/retry)."""
    id: uuid.UUID
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    attempt: int
    cancel_requested: bool


class Rights(BaseModel):
    """How likely a claim is, guessed from what the site shows about the video. Not legal advice."""
    risk: Literal["low", "medium", "high", "unknown"]
    monetised: Literal["likely", "unlikely", "unknown"]  # whether the original earns money from ads
    reasons: list[str]
    advice: list[str]


class SourceOut(Output):
    id: uuid.UUID
    client_id: uuid.UUID
    project_id: uuid.UUID
    title: str | None
    file_name: str | None = Field(validation_alias="origin_name")
    status: Literal["pending", "processing", "ready", "failed", "expired"]
    error: str | None
    bytes: int | None
    duration_s: float | None
    width: int | None
    height: int | None
    progress: list[Step]
    job: Work | None
    live: bool  # a stream that is or was watched: see /live/{id}
    rights: Rights | None  # only for videos from links, and only when the site was asked
    created_at: datetime


class SourcePage(BaseModel):
    items: list[SourceOut]
    next_cursor: str | None


# ---------------------------------------------------------------- live streams
class Buffer(BaseModel):
    held_s: float
    keep_s: float
    last_piece_s: float  # since the newest piece arrived


class Chat(BaseModel):
    name: str
    error: str | None
    messages: int
    per_min: int
    normal_per_min: int


class Gap(BaseModel):
    at: float  # seconds since watching began, here and below
    s: float


class LiveEvent(BaseModel):
    at: float
    kind: Literal["start", "moment", "mark", "lost", "back", "problem", "end"]
    text: str


class LiveLine(BaseModel):
    at: float
    text: str


class Transcript(BaseModel):
    left_out: int
    error: str | None


class LiveState(BaseModel):
    """What is known of a stream, written every few seconds while it is watched."""
    state: Literal["watching", "reconnecting", "ended", "failed"]
    watched_s: float
    missed_s: float
    buffer: Buffer
    chat: Chat | None
    gaps: list[Gap]
    levels: list[list[float]]  # pairs: a second, and how loud it was
    events: list[LiveEvent]
    lines: list[LiveLine]
    transcript: Transcript | None


class MomentClip(Output):
    id: uuid.UUID
    title: str | None
    format: Format
    start_s: float
    end_s: float
    render_status: Literal["queued", "rendering", "ready", "failed"]


class MomentOut(BaseModel):
    id: uuid.UUID
    title: str | None
    state: Literal["waiting", "made"]
    reason: str  # why it was saved
    said: str
    at_s: float  # where it is in the stream
    length_s: float
    start_s: float  # the part that is suggested
    end_s: float
    video_url: str | None  # none: the video was deleted to save space
    clips: list[MomentClip]


class LiveOut(BaseModel):
    source: SourceOut
    url: str
    stopping: bool
    pick_first: bool
    live_transcript: bool
    silent_s: float | None  # since the last news from the worker
    state: LiveState | None  # none: not connected yet
    moments: list[MomentOut]


class Part(Input):
    start_s: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    end_s: Annotated[float, Field(ge=0, allow_inf_nan=False)]


# ---------------------------------------------------------------- clips
class Judged(BaseModel):
    """0 to 10, each."""
    relevance: float | None = None
    engagement: float | None = None
    completeness: float | None = None
    hook: float | None = None
    context: float | None = None


class Why(BaseModel):
    """Why this moment became a clip. A judgement of the moment, not a forecast of views."""
    by: Literal["ai", "sound", "viewers", "live", "whole"]  # whole: the video was too short to choose from
    strategy: Ranking = "engagement"
    score: float | None = None  # 0 to 10: the parts below, weighed by the strategy
    parts: Judged = Judged()
    reason: str = ""
    audience: str = ""
    platform: str | None = None
    confidence: Literal["low", "medium", "high"] | None = None
    flags: list[str] = []  # what to check before it is posted
    livelier_than: float | None = None  # the share of the video that is quieter, 0 to 1


class ClipOut(Output):
    id: uuid.UUID
    client_id: uuid.UUID
    project_id: uuid.UUID
    source_id: uuid.UUID
    title: str | None
    format: Format
    start_s: float
    end_s: float
    score: float | None
    note: str | None  # what did not work as asked in the newest version
    why: Why | None  # null on clips from before this was kept
    joined: int  # how many other clips it was made of; 0: it was cut out of a video
    render_status: Literal["queued", "rendering", "ready", "failed"]
    review_status: ReviewStatus
    assignee: Person | None
    due_at: datetime | None
    version: int  # of the finished video; 0 while there is none
    duration_s: float  # of the finished video, or of the chosen part while there is none
    cover_url: str | None  # works for ten minutes
    error: str | None
    progress: list[Step]
    job: Work | None
    created_at: datetime
    updated_at: datetime


class ClipPage(BaseModel):
    items: list[ClipOut]
    next_cursor: str | None


class Assignment(Input):
    """Only what is sent changes."""
    member_id: uuid.UUID | None = None  # a member who works on this client
    due_at: datetime | None = None


class Task(BaseModel):
    """A project this person leads, or a clip given to them."""
    due_at: datetime | None  # a clip without its own date is due with its project
    project: ProjectOut | None = None
    clip: ClipOut | None = None


class WorkList(BaseModel):
    items: list[Task]  # unfinished, the most urgent first, those without a date last


class Line(Input):
    """A line of the captions, in seconds of the original video."""
    start_s: Annotated[float, Field(ge=0)]
    end_s: Annotated[float, Field(gt=0)]
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[^\x00-\x1f]*$")]


Share = Annotated[float, Field(ge=0, le=1)]


class CropMove(Input):
    """From this second of the original on, the clip shows this part of the picture."""
    at_s: Annotated[float, Field(ge=0)]
    crop: Share | None  # null: it follows by itself again


class NewVersion(Effects):
    """The changes to make. Only a new title or caption is ready at once; everything else renders the clip again."""
    base_version: Annotated[int, Field(ge=0)]  # the version that was edited
    title: Title | None = None
    caption: Text | None = None
    hook: Short | None = None  # empty: no hook
    cover_text: Short | None = None  # empty: chosen automatically
    cover_time: Annotated[float, Field(ge=0)] | None = None  # seconds into the clip; null: chosen automatically
    cover_picture: uuid.UUID | None = None  # an own picture instead; null: a moment of the clip
    crop: Share | None = None  # 0 shows the left edge of the video, 1 the right one; null: chosen automatically
    crop_moves: Annotated[list[CropMove], Field(max_length=50)] | None = None  # all the places chosen for a part of the clip
    lines: Annotated[list[Line], Field(max_length=2000)] | None = None  # all the captions, corrected
    start_s: Annotated[float, Field(ge=0)] | None = None
    end_s: Annotated[float, Field(gt=0)] | None = None
    rewrite: bool = False  # ask the AI for new texts

    @model_validator(mode="after")
    def _something(self) -> NewVersion:
        if not self.changes():
            raise ValueError("nothing to change")
        return self

    def changes(self) -> dict:
        found = self.model_dump(exclude={"base_version"}, exclude_unset=True)
        return {k: v for k, v in found.items() if (v is not None or k in ("cover_time", "cover_picture", "crop"))
                and not (k == "rewrite" and v is False)}


class Check(BaseModel):
    kind: Literal["rights", "campaign", "sensitive", "texts", "hook", "context", "captions", "sound", "brand", "duplicate"]
    text: str


class CheckList(BaseModel):
    """What to look at before this clip goes out. Reminders, not a decision about what is allowed."""
    version: int
    items: list[Check]


class Restore(Input):
    base_version: Annotated[int, Field(ge=0)]  # the newest version this person has seen


class WorkCopy(BaseModel):
    """The clip and what is around it in the original, small enough to edit with. The links work for ten minutes."""
    video_url: str
    strip_url: str  # 16 pictures next to each other, evenly spread
    start_s: float
    end_s: float


class Picture(BaseModel):
    id: uuid.UUID
    url: str  # works for ten minutes


class Join(Input):
    """Finished clips of one project, in the order in which they are shown."""
    clip_ids: Annotated[list[uuid.UUID], Field(min_length=2, max_length=20)]
    title: Title | None = None  # null: made from the first one's

    @model_validator(mode="after")
    def _different(self) -> Join:
        if len(set(self.clip_ids)) < len(self.clip_ids):
            raise ValueError("a clip can be in it once")
        return self


class EditSource(BaseModel):
    available: bool  # originals are deleted after a while; then only the title and the caption can change
    joined: bool  # made of other clips: the same
    duration_s: float | None
    width: int | None
    height: int | None


class Editing(BaseModel):
    """Where the clip editor starts. Times are seconds of the original video, except `cover_time`."""
    version: int
    title: str | None
    caption: str | None  # null: written automatically
    hook: str | None
    cover_text: str | None
    cover_time: float | None
    cover_picture: Picture | None
    start_s: float
    end_s: float
    format: Format
    crop: float | None  # what a person chose
    crop_at: float | None  # where it starts now; null: the whole width is shown
    crop_moves: list[CropMove]
    crop_path: list[list[float]]  # [second, place]: where it is now at every second of the clip: it glides between two points
    crop_people: int  # how many people it follows at most in one scene
    lines: list[Line]
    effects: Effects
    source: EditSource
    work_copy: WorkCopy | None


class VersionOut(Output):
    version: int
    copy_: dict = Field(validation_alias="copy", serialization_alias="copy")
    edit_spec: dict
    brand_kit_version: int | None
    content_hash: str
    subtitles: bool  # there are captions to download as a file
    duration_s: float
    width: int
    height: int
    bytes: int
    created_at: datetime


class VersionList(BaseModel):
    items: list[VersionOut]


class Media(BaseModel):
    """Links that anyone can open for ten minutes."""
    video_url: str
    cover_url: str | None = None


# ---------------------------------------------------------------- dashboard
class StageCount(BaseModel):
    stage: Stage
    projects: int


class DayCount(BaseModel):
    day: date
    clips: int


class Dashboard(BaseModel):
    """Every number is the length of a list that the API also gives, with the same filter."""
    clients: int  # not archived
    videos: int
    videos_failed: int
    clips_ready: int
    clips_failed: int
    to_review: int  # clips waiting for a colleague's decision
    stages: list[StageCount]  # all of them, in the order of the work
    clips_by_day: list[DayCount]  # the last 14 days in the workspace's time zone, today last
    due: list[ProjectOut]  # unfinished projects with a date, the most urgent first
    recent_clips: list[ClipOut]  # finished ones
