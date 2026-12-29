import { queryOptions, useMutation } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import { toast } from '@/ui/toast'
import { contentChanged, type Shown } from './content'
import { dateTime } from './format'
import { useWorkspace } from './session'
import type { Platform } from './social'

export type Post = Schemas['PostOut']
export type PostStatus = Post['status']
export type PostFilters = { start?: string; end?: string; clip_id?: string; client_id?: string; campaign_id?: string; platform?: Platform; status?: PostStatus }

export const POST_STATUS: Record<PostStatus, Shown> = {
  scheduled: { tone: 'wait', text: 'Scheduled' },
  publishing: { tone: 'busy', text: 'Being posted' },
  published: { tone: 'good', text: 'Posted' },
  failed: { tone: 'bad', text: 'Not posted' },
  needs_check: { tone: 'warn', text: 'Check the account' },
  cancelled: { tone: 'off', text: 'Cancelled' },
}
export const postStatus = (p: Post): Shown => (p.problem ? { tone: 'warn', text: 'Will not be posted' } : POST_STATUS[p.status])
export const VISIBILITY: Record<string, string> = {
  public: 'Everyone', unlisted: 'People with the link', private: 'Only the owner',
  PUBLIC_TO_EVERYONE: 'Everyone', MUTUAL_FOLLOW_FRIENDS: 'Friends', FOLLOWER_OF_CREATOR: 'Followers', SELF_ONLY: 'Only the owner',
}

const soon = (p: Post) => p.status === 'publishing' || (p.status === 'scheduled' && Date.parse(p.at) < Date.now() + 5000)
export const postsQuery = (id: string, query: PostFilters) =>
  queryOptions({
    queryKey: ['org', id, 'posts', query],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/posts', { params: { path: { org_id: id }, query } })),
    refetchInterval: (q) => (q.state.data?.items.some(soon) ? 2500 : 60_000),
  })

/** Planned posts of one account that are less than an hour apart. */
export function crowded(posts: Post[]): Set<string> {
  const found = new Set<string>()
  const last = new Map<string, Post>()
  for (const p of posts.toSorted((a, b) => a.at.localeCompare(b.at))) {
    if (p.status !== 'scheduled' && p.status !== 'published') continue
    const before = last.get(p.account_id)
    if (before && Date.parse(p.at) - Date.parse(before.at) < 3_600_000) for (const x of [p, before]) if (x.status === 'scheduled') found.add(x.id)
    last.set(p.account_id, p)
  }
  return found
}

/** Another time for a planned post, with a way back. `onMoved` runs even if the form is gone by then: the list may arrive
 * first and redraw it, and then callbacks given to `mutate` are dropped. */
export function useMove(zone: string, onMoved?: () => void) {
  const { id } = useWorkspace()
  const move = useMutation({
    mutationFn: ({ post, at }: { post: Post; at: string; back?: boolean }) =>
      get(api.PATCH('/api/v1/orgs/{org_id}/posts/{post_id}', { params: { path: { org_id: id, post_id: post.id } }, body: { publish_at: at } })),
    onSuccess: (_, { post, at, back }) => {
      const text = `${post.title ?? 'The clip'} goes out ${dateTime(at, zone)}.`
      if (back) toast.ok(text)
      else toast.undo(text, () => move.mutate({ post, at: post.at, back: true }))
      onMoved?.()
    },
    onError: toast.bad,
    onSettled: () => contentChanged(id),
  })
  return move
}
