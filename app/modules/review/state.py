"""Where clips and projects stand. The content module uses this when a clip changes, the review module when somebody
decides. Nobody sets these by hand."""
from __future__ import annotations

import uuid

from sqlalchemy import select, update

from app.core.tenancy import TenantSession
from app.modules.content.models import Clip, ContentProject
from app.modules.notifications import service as notifications
from app.modules.posts.models import Post
from app.modules.review.models import ApprovalRequest

# How far a clip is. A rejected one doesn't hold its project back
RANK = {"draft": 0, "changes_requested": 0, "internal_review": 1, "internal_approved": 1, "client_review": 2, "approved": 3}
STAGES = "production", "internal_review", "client_review", "approved", "scheduled", "published"


def close_requests(s: TenantSession, clip_id: uuid.UUID, status: str) -> None:
    """Questions about an older version need no answer any more."""
    closed = s.scalars(update(ApprovalRequest).where(
        ApprovalRequest.clip_id == clip_id, ApprovalRequest.status == "pending").values(status=status)
        .returning(ApprovalRequest.id)).all()
    if closed:
        notifications.over(s, *map(asked, closed))


def asked(request_id: uuid.UUID) -> str:
    """The event of asking, by which people were told."""
    return f"asked:{request_id}"


def set_clip(s: TenantSession, clip: Clip, status: str) -> None:
    clip.review_status = status
    s.flush()
    follow(s, clip.project_id)


def follow(s: TenantSession, project_id: uuid.UUID) -> None:
    """A project is as far as the clip that is least far."""
    project = s.scalar(select(ContentProject).where(ContentProject.id == project_id).with_for_update())
    if project.stage == "archived":
        return
    clips = s.execute(select(Clip.id, Clip.review_status).where(Clip.project_id == project_id)).all()
    posts: dict[uuid.UUID, set[str]] = {}
    for clip_id, status in s.execute(select(Post.clip_id, Post.status).join(Clip, Clip.id == Post.clip_id)
                                     .where(Clip.project_id == project_id, Post.status != "cancelled")):
        posts.setdefault(clip_id, set()).add(status)
    ranks = [RANK[x] if x != "approved" or clip_id not in posts else 5 if posts[clip_id] == {"published"} else 4
             for clip_id, x in clips if x in RANK]
    if ranks and (least := min(ranks)):
        project.stage = STAGES[least]
    elif project.stage in STAGES:
        project.stage = "production"
