import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import { queryClient } from './query'

export type Project = Schemas['ProjectOut']
export type Source = Schemas['SourceOut']
export type Clip = Schemas['ClipOut']
export type Brand = Schemas['BrandOut']
export type Options = Schemas['Options']
export type Format = Clip['format']

export const FORMATS: Record<Format, string> = {
  vertical: 'Vertical 9:16', portrait: 'Portrait 4:5', square: 'Square 1:1', landscape: 'Landscape 16:9',
}
export const CAPTIONS: Record<Schemas['Kit']['caption_style'] & string, string> = {
  pop: 'Word by word', box: 'Word by word, on a box', classic: 'Classic', minimal: 'Small, on a dark box', none: 'No captions',
}
type Look = NonNullable<Schemas['Kit']['captions']>
export const FONTS: Record<Exclude<Look['font'], null | undefined>, string> = {
  montserrat: 'Montserrat', poppins: 'Poppins', anton: 'Anton', bebas_neue: 'Bebas Neue', archivo_black: 'Archivo Black', oswald: 'Oswald', bangers: 'Bangers', own: 'Own font',
}
/** Languages by their code. Speech in them is recognised, and captions can be translated into them. */
const CODES: Exclude<Schemas['Options']['spoken_language'], null | undefined>[] = ['en', 'hi', 'bn', 'mr', 'ta', 'te', 'gu', 'kn', 'ml', 'pa', 'ur', 'ar', 'cs', 'da', 'de', 'el', 'es', 'fi', 'fr', 'he', 'hu', 'id', 'it', 'ms', 'nl', 'no', 'pl', 'pt', 'ro', 'ru', 'sv', 'sw', 'tr', 'uk', 'vi']
const names = new Intl.DisplayNames(['en'], { type: 'language' })
export const LANGUAGES = CODES.map((code) => [code, names.of(code) ?? code] as const)
/** What makes a moment good. The AI looks for it. */
export const RANKINGS: Record<Schemas['Kit']['ranking'] & string, string> = {
  engagement: 'Strong hooks and reactions', entertainment: 'Entertaining moments', gaming: 'Gaming highlights', educational: 'Useful lessons',
  storytelling: 'Small stories', thought_leadership: 'Expert opinions', promotional: 'Reasons to buy', podcast: 'Quotable podcast moments', interview: 'Questions with good answers',
}
/** What the engine can add to a clip. */
export type Switch = 'captions' | 'hook' | 'cover_intro' | 'tease' | 'replay' | 'jump_cuts' | 'zoom' | 'beat' | 'progress_bar'
export const SWITCHES: Record<Switch, string> = {
  captions: 'Captions',
  hook: 'Hook text at the start',
  cover_intro: 'Cover as the first frames',
  tease: 'Start with a glimpse of the best moment',
  replay: 'End with a slow replay',
  jump_cuts: 'Cut out silent gaps',
  zoom: 'Zoom in on strong moments',
  beat: 'Background beat',
  progress_bar: 'Progress bar',
}
export const STAGES: Record<Project['stage'], string> = {
  brief: 'Brief', intake: 'Collecting videos', production: 'In production', internal_review: 'Internal review',
  client_review: 'Client review', approved: 'Approved', scheduled: 'Scheduled', published: 'Published', archived: 'Archived',
}
/** The stages people set by hand. The others follow from reviews and publishing. */
export const MANUAL_STAGES = ['brief', 'intake', 'production', 'archived'] as const

/** What /clips and /sources can be narrowed down to. */
export type Filters = { client_id?: string; project_id?: string; source_id?: string; q?: string; cursor?: string; limit?: number }

const POLL = 2500
/** A job that waits or runs changes by itself, so ask again soon. Otherwise nothing is asked for. */
export const moving = (x: { job: Pick<Schemas['Work'], 'status'> | null }) => x.job?.status === 'queued' || x.job?.status === 'running'

// Every answer has a new link to the same picture. Keeping the first one for a while spares loading it again each time
const links = new Map<string, { url: string; until: number }>()
function steady(c: Clip): Clip {
  if (!c.cover_url) return c
  const key = `${c.id}/${c.version}`
  const known = links.get(key)
  if (known && known.until > Date.now()) return { ...c, cover_url: known.url }
  links.set(key, { url: c.cover_url, until: Date.now() + 8 * 60_000 })
  return c
}

export const projectsQuery = (id: string, query: Pick<Filters, 'client_id' | 'q' | 'cursor' | 'limit'> & { stage?: Project['stage']; campaign_id?: string; mine?: boolean; sort?: 'newest' | 'due' } = {}) =>
  queryOptions({
    queryKey: ['org', id, 'projects', query],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/projects', { params: { path: { org_id: id }, query } })),
  })

/** Can videos be added with a link on this server? */
export const linksQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'links'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/links', { params: { path: { org_id: id } } })),
    staleTime: Infinity,
  })

export const projectQuery = (id: string, project_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'project', project_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/projects/{project_id}', { params: { path: { org_id: id, project_id } } })),
  })

export const sourcesQuery = (id: string, query: Filters & { status?: Source['status'] } = {}) =>
  queryOptions({
    queryKey: ['org', id, 'sources', query],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/sources', { params: { path: { org_id: id }, query } })),
    refetchInterval: (q) => (q.state.data?.items.some(moving) ? POLL : false),
  })

export const clipsQuery = (id: string, query: Filters & { render_status?: Clip['render_status']; review_status?: Clip['review_status']; made_on?: string; mine?: boolean; unplanned?: boolean } = {}) =>
  queryOptions({
    queryKey: ['org', id, 'clips', query],
    queryFn: async () => {
      const page = await get(api.GET('/api/v1/orgs/{org_id}/clips', { params: { path: { org_id: id }, query } }))
      return { ...page, items: page.items.map(steady) }
    },
    refetchInterval: (q) => (q.state.data?.items.some(moving) ? POLL : false),
  })

export const clipQuery = (id: string, clip_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'clip', clip_id],
    queryFn: async () => steady(await get(api.GET('/api/v1/orgs/{org_id}/clips/{clip_id}', { params: { path: { org_id: id, clip_id } } }))),
    refetchInterval: (q) => (q.state.data && moving(q.state.data) ? POLL : false),
  })

export const versionsQuery = (id: string, clip_id: string, version: number) =>
  queryOptions({
    queryKey: ['org', id, 'clip', clip_id, 'versions', version], // a new version makes a new list
    queryFn: async () =>
      (await get(api.GET('/api/v1/orgs/{org_id}/clips/{clip_id}/versions', { params: { path: { org_id: id, clip_id } } }))).items,
  })

export const editingQuery = (id: string, clip_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'editing', clip_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/clips/{clip_id}/editing', { params: { path: { org_id: id, clip_id } } })),
    staleTime: Infinity, // what is being edited must not change by itself
    gcTime: 0,
  })

export const media = (id: string, clip_id: string, version: number, download = false) =>
  get(api.GET('/api/v1/orgs/{org_id}/clips/{clip_id}/media', { params: { path: { org_id: id, clip_id }, query: { version, download } } }))

export const mediaQuery = (id: string, clip_id: string, version: number) =>
  queryOptions({
    queryKey: ['org', id, 'clip', clip_id, 'media', version],
    queryFn: () => media(id, clip_id, version),
    staleTime: 8 * 60_000, // the links work for ten minutes, and a new one would restart the player
    gcTime: 8 * 60_000,
    refetchOnWindowFocus: false,
  })

export const brandsQuery = (id: string, client_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'brands', client_id],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/clients/{client_id}/brands', { params: { path: { org_id: id, client_id } } }))).items,
  })

export const brandQuery = (id: string, brand_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'brand', brand_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/brands/{brand_id}', { params: { path: { org_id: id, brand_id } } })),
    refetchInterval: (q) => (q.state.data?.preview.status === 'working' ? 1500 : false),
  })

/** With a client: what a project of this client can start with. */
export const templatesQuery = (id: string, client_id?: string) =>
  queryOptions({
    queryKey: ['org', id, 'templates', client_id],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/templates', { params: { path: { org_id: id }, query: { client_id } } }))).items,
  })

export const checksQuery = (id: string, clip_id: string, version: number) =>
  queryOptions({
    queryKey: ['org', id, 'clip', clip_id, 'checks', version],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/clips/{clip_id}/checks', { params: { path: { org_id: id, clip_id } } })),
  })

export const dashboardQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'dashboard'],
    queryFn: async () => {
      const now = await get(api.GET('/api/v1/orgs/{org_id}/dashboard', { params: { path: { org_id: id } } }))
      return { ...now, recent_clips: now.recent_clips.map(steady) }
    },
    refetchInterval: 30_000,
  })

export const jobsQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'jobs'],
    queryFn: async () => {
      const { items } = await get(api.GET('/api/v1/orgs/{org_id}/jobs', { params: { path: { org_id: id }, query: { limit: 60 } } }))
      const seen = new Set<string>() // the newest job of each video and clip says how it stands
      return items.filter((j) => !seen.has(j.subject_id) && seen.add(j.subject_id))
    },
    refetchInterval: (q) => (q.state.data?.some((j) => moving({ job: j })) ? POLL : 60_000),
  })

export const workQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'work'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/work', { params: { path: { org_id: id } } }))).items,
  })

/** Something about videos, clips or projects changed. */
export const contentChanged = (id: string) =>
  Promise.all(['approvals', 'posts', 'projects', 'project', 'work', 'campaigns', 'campaign', 'sources', 'clips', 'clip', 'live', 'jobs', 'dashboard'].map((kind) => queryClient.invalidateQueries({ queryKey: ['org', id, kind] })))

// ---------------------------------------------------------------- in words
export type Shown = { tone: 'wait' | 'busy' | 'good' | 'warn' | 'bad' | 'off'; text: string }

function working(job: Schemas['Work'] | null, busy: string): Shown | null {
  if (job?.cancel_requested && moving({ job })) return { tone: 'busy', text: 'Stopping' }
  if (job?.status === 'queued') return { tone: 'wait', text: job.attempt > 0 ? 'Waiting to try again' : 'Waiting' }
  if (job?.status === 'running') return { tone: 'busy', text: busy }
  if (job?.status === 'cancelled') return { tone: 'off', text: 'Stopped' }
  return null
}

export function sourceStatus(s: Source): Shown {
  const now = working(s.job, s.live ? 'Watching live' : 'Finding the best moments')
  if (now) return now
  if (s.status === 'failed') return { tone: 'bad', text: 'Failed' }
  if (s.status === 'expired') return { tone: 'off', text: 'Original deleted' }
  return s.status === 'ready' ? { tone: 'good', text: 'Done' } : { tone: 'wait', text: 'Waiting' }
}

/** Where a finished clip is on its way to the client and to a post. */
export const REVIEW: Record<Clip['review_status'], Shown> = {
  draft: { tone: 'good', text: 'Ready' },
  internal_review: { tone: 'wait', text: 'In review' },
  internal_approved: { tone: 'good', text: 'Ready for the client' },
  client_review: { tone: 'wait', text: 'With the client' },
  changes_requested: { tone: 'warn', text: 'Changes requested' },
  approved: { tone: 'good', text: 'Approved' },
  rejected: { tone: 'bad', text: 'Rejected' },
}

export function clipStatus(c: Clip): Shown {
  const now = working(c.job, 'Making the clip')
  if (now) return now
  if (c.render_status === 'failed') return { tone: 'bad', text: 'Failed' }
  return c.render_status === 'ready' ? REVIEW[c.review_status] : { tone: 'wait', text: 'Waiting' }
}
