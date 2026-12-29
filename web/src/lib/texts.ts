import { queryOptions } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'

export type Written = Schemas['TextOut']
export type PostKind = Exclude<Written['kind'], 'ideas'>
export const POST_KINDS: Record<PostKind, string> = {
  linkedin: 'LinkedIn post', x: 'Thread for X', newsletter: 'Part of a newsletter', blog_outline: 'Outline of an article', quote_card: 'Quote as a picture',
}

export const textsQuery = (id: string, clip_id: string) =>
  queryOptions({
    queryKey: ['org', id, 'texts', clip_id],
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/clips/{clip_id}/texts', { params: { path: { org_id: id, clip_id } } }))).items,
    refetchInterval: (q) => (q.state.data?.some((t) => t.status === 'writing') ? 1500 : false),
  })
