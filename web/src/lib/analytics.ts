import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import { CAPTIONS, FORMATS, RANKINGS } from './content'
import { number } from './format'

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

// ---------------------------------------------------------------- what works for a client
export type Finding = Schemas['Finding']
export type Insight = Schemas['PlatformInsights']

export const insightsQuery = (id: string, client_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'analytics', 'insights', client_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/analytics/clients/{client_id}/insights', { params: { path: { org_id: id, client_id } } })),
  })

export const newestInsightsQuery = (id: string) =>
  queryOptions({
    queryKey: ['org', id, 'analytics', 'insights'],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/analytics/insights', { params: { path: { org_id: id } } }))).items,
  })

const HOOK_WORDS: Record<string, string> = {
  curiosity: 'with a hook that makes curious', question: 'with a hook that asks a question', bold_claim: 'with a bold claim as the hook', own: 'with a hook in your own words', none: 'without a hook',
}
const TIMES: Record<string, string> = { morning: 'posted in the morning (5 to 12)', afternoon: 'posted in the afternoon (12 to 17)', evening: 'posted in the evening (17 to 22)', night: 'posted at night (22 to 5)' }
const LENGTHS: Record<string, string> = { 'Under 20 s': 'under 20 seconds', '20 to 35 s': 'of 20 to 35 seconds', '35 to 60 s': 'of 35 to 60 seconds', '60 s or more': 'of a minute or more' }

/** Which clips a finding is about: "clips with a hook that asks a question". */
export function kind(f: Pick<Finding, 'factor' | 'value'>): string {
  const v = f.value
  const words: Record<Finding['factor'], () => string | undefined> = {
    hook: () => HOOK_WORDS[v],
    length: () => LENGTHS[v],
    captions: () => (v === 'none' ? 'without captions' : `with captions “${groupName('captions', v)}”`),
    goal: () => `made for “${groupName('goal', v)}”`,
    format: () => `in the format ${FORMATS[v as keyof typeof FORMATS] ?? v}`,
    time: () => TIMES[v],
    day: () => (v === 'weekend' ? 'posted at the weekend' : 'posted from Monday to Friday'),
  }
  return `clips ${words[f.factor]() ?? v}`
}
/** 1.84 -> "84% more views", 2.4 -> "2.4 times the views", 0.6 -> "40% fewer views" */
export const difference = (ratio: number) =>
  ratio >= 2 ? `${number(ratio)} times the views` : ratio >= 1 ? `${Math.round((ratio - 1) * 100)}% more views` : `${Math.round((1 - ratio) * 100)}% fewer views`
