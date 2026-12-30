"""Every table, so that Alembic and the schema tests see them all."""
from app.core.models import Base
from app.core.rate_limit import RateLimit
from app.core.running import Heartbeat, Switch
from app.modules.ai_gateway.models import AiRun
from app.modules.analytics.models import LearnedModel, PostNumbers
from app.modules.audit.models import AuditEvent
from app.modules.billing.models import BillingAccount, Invoice, InvoiceNumber, PaymentEvent, Plan, ProviderPrice, Subscription, Usage
from app.modules.brands.models import Brand
from app.modules.campaigns.models import Campaign
from app.modules.clients.models import Client, ClientAssignment
from app.modules.content.models import Clip, ClipVersion, ContentProject, SourceVideo
from app.modules.credentials.models import Credential
from app.modules.identity.models import User, UserSession, UserToken
from app.modules.leaving.models import ErasedWorkspace, Export, KeptInvoice
from app.modules.notifications.models import Notification
from app.modules.platform.models import AdminEvent, AdminKey
from app.modules.posts.models import Post
from app.modules.production.models import Job, UnusedFile
from app.modules.reports.models import Report, ReportLink, ReportSchedule, Snapshot
from app.modules.review.models import ApprovalDecision, ApprovalLink, ApprovalRequest, Comment
from app.modules.drive.models import DriveLogin
from app.modules.social.models import SocialAccount, SocialConnection
from app.modules.templates.models import Template
from app.modules.texts.models import WrittenText
from app.modules.uploads.models import Upload
from app.modules.workspaces.models import Invitation, Membership, Organization, Role

__all__ = ["AdminEvent", "AdminKey", "Heartbeat", "Switch", "AiRun", "ApprovalDecision", "ApprovalLink", "ApprovalRequest", "AuditEvent", "Base", "BillingAccount", "Brand", "Campaign", "Client", "ClientAssignment", "Clip", "ClipVersion", "Comment", "ContentProject", "Credential", "ErasedWorkspace", "Export", "KeptInvoice", "Invitation", "Invoice", "InvoiceNumber", "Job", "Membership",
           "Notification", "Organization", "PaymentEvent", "Plan", "ProviderPrice", "Subscription", "Post", "PostNumbers", "LearnedModel", "RateLimit", "Role", "DriveLogin", "Report", "ReportLink", "ReportSchedule", "Snapshot", "SocialAccount", "SocialConnection", "SourceVideo", "Template", "UnusedFile", "Upload", "Usage", "User", "UserSession", "UserToken", "WrittenText"]
