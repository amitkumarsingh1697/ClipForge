import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import { CAPTIONS, RANKINGS } from './content'

export type Overview = Schemas['Overview']
export type PlatformResults = Schemas['PlatformResults']
export type PostResult = Schemas['PostResult']
export type By = keyof PlatformResults['groups']

export const PERIODS = [['7', 'Last 7 days'], ['30', 'Last 30 days'], ['90', 'Last 90 days'], ['366', 'Last year']] as const

export const overviewQuery = (id: string, days: number) =>
  queryOptions({
    queryKey: ['org', id, 'analytics', 'overview', days],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/analytics/overview', { params: { path: { org_id: id }, query: { days } } })),
  })

export const resultsQuery = (id: string, client_id: string, days: number, campaign_id?: string) =>
  queryOptions({
    queryKey: ['org', id, 'analytics', client_id, days, campaign_id ?? 'all'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/analytics/clients/{client_id}', { params: { path: { org_id: id, client_id }, query: { days, campaign_id } } })),
  })

export const postResultsQuery = (id: string, post_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'analytics', 'post', post_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/analytics/posts/{post_id}', { params: { path: { org_id: id, post_id } } })),
  })

/** Of the posts that were tried. Null when there was none. */
export const successRate = (w: { published: number; failed: number }) =>
  w.published + w.failed ? Math.round((100 * w.published) / (w.published + w.failed)) : null

export const BY: Record<By, string> = { hook: 'Hook', length: 'Length', captions: 'Captions', goal: 'Goal of the clip', campaign: 'Campaign' }
const HOOKS: Record<string, string> = { curiosity: 'Makes curious', question: 'Asks a question', bold_claim: 'Bold claim', own: 'Own words', none: 'No hook' }
const NAMES: Partial<Record<By, Record<string, string>>> = { hook: HOOKS, captions: CAPTIONS, goal: RANKINGS }
export const groupName = (by: By, name: string) => NAMES[by]?.[name] ?? name

export type Sort = 'views' | 'fewest' | 'newest'
/** Posts whose views are unknown come last: nobody knows whether they did well. */
export function sorted(posts: PostResult[], by: Sort): PostResult[] {
  if (by === 'newest') return posts
  const sign = by === 'views' ? -1 : 1
  return [...posts].sort((a, b) => (a.views === null ? 1 : 0) - (b.views === null ? 1 : 0) || sign * ((a.views ?? 0) - (b.views ?? 0)))
}

/** Round steps for an axis from zero: 0, half and top. */
export function top(most: number): number {
  for (let unit = 1; ; unit *= 10) for (const step of [2, 4, 6, 10]) if (step * unit >= most) return step * unit
}
export const short = (n: number) => new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(n)
