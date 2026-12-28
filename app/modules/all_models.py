"""Every table, so that Alembic and the schema tests see them all."""
from app.core.models import Base
from app.core.rate_limit import RateLimit
from app.modules.audit.models import AuditEvent
from app.modules.brands.models import Brand
from app.modules.clients.models import Client, ClientAssignment
from app.modules.content.models import Clip, ClipVersion, ContentProject, SourceVideo
from app.modules.credentials.models import Credential
from app.modules.identity.models import User, UserSession, UserToken
from app.modules.production.models import Job, UnusedFile
from app.modules.uploads.models import Upload
from app.modules.workspaces.models import Invitation, Membership, Organization, Role

__all__ = ["AuditEvent", "Base", "Brand", "Client", "ClientAssignment", "Clip", "ClipVersion", "ContentProject", "Credential", "Invitation", "Job", "Membership",
           "Organization", "RateLimit", "Role", "SourceVideo", "UnusedFile", "Upload", "User", "UserSession", "UserToken"]
