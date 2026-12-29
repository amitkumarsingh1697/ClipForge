import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import { addDays, addMonths, dayOf, monday } from './format'

export type ReportItem = Schemas['ReportItem']
export type Period = 'week' | 'month' | 'other'

const EVERY = 3000 // while the platforms are asked

export const reportsQuery = (id: string, query: { client_id?: string; cursor?: string } = {}) =>
  queryOptions({
    queryKey: ['org', id, 'reports', query],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/reports', { params: { path: { org_id: id }, query } })),
    refetchInterval: (q) => (q.state.data?.items.some((r) => r.status === 'collecting') ? EVERY : false),
  })

export const reportQuery = (id: string, report_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'report', report_id],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/reports/{report_id}', { params: { path: { org_id: id, report_id } } })),
    refetchInterval: (q) => (q.state.data?.status === 'collecting' ? EVERY : false),
  })

export const reportLinksQuery = (id: string, report_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'report-links', report_id],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/reports/{report_id}/links', { params: { path: { org_id: id, report_id } } }))).items,
  })

export const schedulesQuery = (id: string, client_id?: string) =>
  queryOptions({
    queryKey: ['org', id, 'report-schedules', client_id],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/report-schedules', { params: { path: { org_id: id }, query: { client_id } } }))).items,
  })

/** The last whole week from Monday, or the last whole month, on the client's clock. */
export function lastPeriod(period: 'week' | 'month', timeZone: string, now = new Date().toISOString()): { first: string; last: string; title: string } {
  const today = dayOf(now, timeZone)
  if (period === 'week') {
    const first = addDays(monday(today), -7)
    return { first, last: addDays(first, 6), title: 'Weekly report' }
  }
  const first = addMonths(today, -1)
  const name = new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${first}T00:00:00Z`))
  return { first, last: addDays(addMonths(today, 0), -1), title: `Report for ${name}` }
}
