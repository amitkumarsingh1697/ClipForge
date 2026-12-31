import { queryOptions } from '@tanstack/react-query'
import { api, get } from '@/api/client'

export const overviewQuery = queryOptions({
  queryKey: ['admin', 'overview'],
  queryFn: () => get(api.GET('/api/v1/admin/overview')),
  refetchInterval: (q) => (q.state.error ? false : 15_000),
  retry: false,
})

export const JOB_KIND: Record<string, string> = { ingest: 'Watching a video', live: 'Live stream', render: 'Making a clip', preview: 'Making a preview', write: 'Writing texts' }
