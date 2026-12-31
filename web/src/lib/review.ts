import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import { CAPTIONS, SWITCHES, type Switch } from './content'
import { duration } from './format'

export type Request = Schemas['RequestOut']
export type Comment = Schemas['CommentOut']
export type ApprovalLink = Schemas['LinkOut']
export type Version = Schemas['VersionOut']

export const approvalsQuery = (id: string, query: { client_id?: string; stage?: Request['stage']; cursor?: string } = {}) =>
  queryOptions({
    queryKey: ['org', id, 'approvals', query],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/approvals', { params: { path: { org_id: id }, query } })),
    refetchInterval: 60_000,
    refetchOnMount: 'always', // whoever opens the queue wants to see what waits now
  })

export const linksQuery = (id: string, query: { client_id?: string; clip_id?: string }) =>
  queryOptions({
    queryKey: ['org', id, 'links', query],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/approval-links', { params: { path: { org_id: id }, query } }))).items,
    refetchOnMount: 'always',
    refetchInterval: 60_000,
  })

/** Everything that was asked and decided about one clip, the newest first. */
export const requestsQuery = (id: string, clip_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'clip', clip_id, 'requests'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/clips/{clip_id}/approval-requests', { params: { path: { org_id: id, clip_id } } }))).items,
    refetchOnMount: 'always',
  })

export const commentsQuery = (id: string, clip_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'clip', clip_id, 'comments'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/clips/{clip_id}/comments', { params: { path: { org_id: id, clip_id } } }))).items,
    refetchInterval: 20_000, // colleagues may be writing about the same clip
  })

export const DECIDED: Record<Request['status'], string> = {
  pending: 'waits for a decision', approved: 'approved', changes_requested: 'asked for changes', rejected: 'rejected',
  superseded: 'no longer needed, because the clip was changed', cancelled: 'taken back',
}

/** Comments with their answers. */
export function threads(all: Comment[]): { first: Comment; answers: Comment[] }[] {
  return all.filter((c) => !c.parent_id).map((first) => ({ first, answers: all.filter((c) => c.parent_id === first.id) }))
}

/** Who is still named in the text: people also delete a name again. */
export const mentioned = (text: string, people: { id: string; name: string }[]) =>
  people.filter((p) => new RegExp(`@${p.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{L}\\p{N}])`, 'u').test(text)).map((p) => p.id)

export type Difference = { what: string; before: string; after: string }

const words = (v: unknown) => (typeof v === 'string' && v.trim() ? v.trim() : 'None')
const onOff = (v: unknown) => (v ? 'On' : 'Off')
const spoken = (v: unknown) => (Array.isArray(v) ? v.map((w: { word?: string; text?: string }) => w.word ?? w.text ?? '').join(' ').replace(/\s+/g, ' ').trim() : '')

/** What people would notice between two versions, in words. */
export function differences(a: Version, b: Version): Difference[] {
  const found: Difference[] = []
  const add = (what: string, before: string, after: string) => {
    if (before !== after) found.push({ what, before, after })
  }
  const [x, y] = [a.edit_spec, b.edit_spec] as Record<string, unknown>[] as [Record<string, unknown>, Record<string, unknown>]
  add('Title', words(x.title), words(y.title))
  add('Hook', x.hook ? words(x.hook_text) : 'None', y.hook ? words(y.hook_text) : 'None')
  add('Text for posts', words(a.copy.instagram), words(b.copy.instagram))
  add('Text on the cover', words(x.cover_text), words(y.cover_text))
  if ((x.cover_picture ?? null) !== (y.cover_picture ?? null)) add('Picture on the cover', x.cover_picture ? 'An own picture' : 'From the clip', y.cover_picture ? (x.cover_picture ? 'Another own picture' : 'An own picture') : 'From the clip')
  const part = (s: Record<string, unknown>) => `${duration(Number(s.start_s))} to ${duration(Number(s.end_s))}`
  if (x.start_s !== y.start_s || x.end_s !== y.end_s) found.push({ what: 'Part of the video', before: part(x), after: part(y) })
  add('Length', duration(a.duration_s), duration(b.duration_s))
  const style = (v: unknown) => CAPTIONS[v as keyof typeof CAPTIONS] ?? CAPTIONS.pop
  if (x.captions && y.captions) add('Look of the captions', style(x.caption_style), style(y.caption_style))
  if (spoken(x.words) !== spoken(y.words)) found.push({ what: 'Words in the captions', before: spoken(x.words) || 'None', after: spoken(y.words) || 'None' })
  if ((x.crop ?? null) !== (y.crop ?? null)) {
    const crop = (v: unknown) => (typeof v === 'number' ? `${Math.round(v * 100)}% from the left` : 'Chosen automatically')
    found.push({ what: 'Part of the picture', before: crop(x.crop), after: crop(y.crop) })
  }
  for (const key of Object.keys(SWITCHES) as Switch[]) if (key !== 'hook') add(SWITCHES[key], onOff(x[key]), onOff(y[key]))
  return found
}
