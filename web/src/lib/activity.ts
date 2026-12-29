import type { Schemas } from '@/api/client'

/** What each entry of the activity log says. activity.test.ts fails when the API records something that is not here. */
export const ACTIONS: Record<string, string> = {
  'account.connected': 'connected a social account',
  'account.disconnected': 'disconnected a social account',
  'report.created': 'made a report',
  'report.sent': 'sent a report to the client',
  'report.deleted': 'deleted a report',
  'report_link.revoked': 'withdrew the link to a report',
  'workspace.logo_changed': 'changed the agency logo',
  'workspace.logo_removed': 'removed the agency logo',
  'drive.connected': 'connected their Google Drive',
  'drive.disconnected': 'disconnected their Google Drive',
  'post.cancelled': 'cancelled a post',
  'post.checked': 'checked whether a clip was posted',
  'post.moved': 'moved a post',
  'post.retried': 'tried a post again',
  'post.scheduled': 'scheduled a post',
  'ai_key.removed': 'removed an AI key',
  'ai_key.saved': 'saved an AI key',
  'ai_model.chosen': 'chose the AI model',
  'approval_link.revoked': 'withdrew an approval link',
  'brand.changed': 'changed a brand kit',
  'brand.created': 'created a brand',
  'brand.logo_changed': 'changed a brand logo',
  'brand.logo_removed': 'removed a brand logo',
  'brand.font_changed': 'changed the font of a brand',
  'brand.font_removed': 'removed the font of a brand',
  'text.approval_removed': 'took back the approval of a text',
  'text.approved': 'approved a text',
  'text.changed': 'changed a text',
  'text.created': 'made a text from a clip',
  'text.deleted': 'deleted a text',
  'template.changed': 'changed a template',
  'template.created': 'created a template',
  'template.deleted': 'deleted a template',
  'campaign.changed': 'changed a campaign',
  'campaign.created': 'created a campaign',
  'client.changed': 'changed a client',
  'client.created': 'added a client',
  'client.team_changed': 'changed the team of a client',
  'clip.approved': 'approved a clip',
  'clip.assigned': 'gave out a clip',
  'clip.changes_requested': 'asked for changes to a clip',
  'clip.deleted': 'deleted a clip',
  'clip.edited': 'edited a clip',
  'clip.rejected': 'rejected a clip',
  'clip.restored': 'went back to an older version of a clip',
  'clip.review_withdrawn': 'took back a clip from review',
  'clip.sent_to_client': 'sent a clip to the client',
  'clip.sent_to_review': 'sent a clip for review',
  'comment.added': 'commented on a clip',
  'invitation.revoked': 'withdrew an invitation',
  'job.cancelled': 'stopped a job',
  'job.retried': 'tried a job again',
  'member.invited': 'invited',
  'member.joined': 'joined the workspace',
  'member.removed': 'removed a team member',
  'member.restored': 'let a team member in again',
  'member.role_changed': 'changed a role',
  'member.suspended': 'suspended a team member',
  'project.changed': 'changed a project',
  'project.created': 'created a project',
  'role.changed': 'changed the role',
  'role.created': 'created the role',
  'source.added': 'added a video',
  'source.deleted': 'deleted a video',
  'upload.completed': 'uploaded a file',
  'workspace.changed': 'changed the workspace settings',
  'workspace.created': 'created the workspace',
}

/** The name of the thing, when the entry has one. */
export function subject(e: Schemas['EventOut']): string | null {
  const { name, title, email, provider, before, after } = e.detail as Record<string, unknown>
  if (typeof before === 'string' && typeof after === 'string') return `from ${before} to ${after}`
  const found = [name, title, email, provider].find((v) => typeof v === 'string' && v)
  return e.subject_type === 'workspace' ? null : ((found as string | undefined) ?? null)
}

/** The log keeps "Name <email>". The name is enough to read, and the email is there on hover. */
export const actor = (label: string) => label.replace(/ <[^>]*>$/, '')
