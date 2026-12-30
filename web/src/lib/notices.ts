import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'

export type Notice = Schemas['NoticeOut']
export type NoticeKind = Notice['kind']

/** What each kind is called where people choose. */
export const KINDS: Record<NoticeKind, [string, string]> = {
  review_asked: ['A clip waits for your review', 'When a colleague sends one, or a new version of it'],
  reviewed: ['A colleague decided', 'About clips you edit, lead or sent for review'],
  client_answered: ['The client answered', 'They approved, asked for changes or wrote a comment'],
  mentioned: ['Someone mentioned you', 'With @ and your name in a comment'],
  commented: ['New comments', 'On clips you edit or lead, and answers to you'],
  assigned: ['You were given work', 'A clip, a project or a campaign'],
  video_ready: ['A video is processed', 'Its best moments were found'],
  failed: ['Something went wrong', 'A video or clip of yours could not be processed'],
  account_broken: ['An account has to be connected again', 'Or its permission ends within a week'],
  posted: ['A clip is posted', 'One that you scheduled, or of a project you lead'],
  post_failed: ['A clip could not be posted', 'Or somebody has to check whether it was'],
  report_ready: ['A report made itself', 'It waits for you, or it could not be sent'],
  report_sent: ['A report was sent', 'By itself, to the client'],
  billing: ['Your plan and your data', 'Invoices, failed payments, the end of a trial, and finished downloads'],
  client_asked: ['A video waits for your approval', 'When the agency sends you one'],
  agency_wrote: ['The agency wrote to you', 'A comment on one of your videos'],
}

export const noticesQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'notices'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/notifications', { params: { path: { org_id: id }, query: { limit: 50 } } })),
    refetchInterval: 30_000,
  })

export const choicesQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'notice-choices'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/notification-choices', { params: { path: { org_id: id } } }))).items,
  })
