import { useMutation } from '@tanstack/react-query'
import { api, get } from '@/api/client'
import { clipQuery, contentChanged, type Clip } from '@/lib/content'
import { queryClient } from '@/lib/query'
import { commentsQuery, type Comment, type Request } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { toast } from '@/ui/toast'

/** Asking for a review, taking it back, and deciding. */
export function useReview(clip: Clip) {
  const { id } = useWorkspace()
  const after = {
    onSuccess: (now: Clip) => queryClient.setQueryData(clipQuery(id, clip.id).queryKey, now),
    onSettled: () => contentChanged(id),
  }
  return {
    ask: useMutation({
      mutationFn: (note: string) =>
        get(api.POST('/api/v1/orgs/{org_id}/clips/{clip_id}/approval-requests', { params: { path: { org_id: id, clip_id: clip.id } }, body: { version: clip.version, note: note || null } })),
      ...after,
    }),
    withdraw: useMutation({
      mutationFn: (request_id: string) => get(api.DELETE('/api/v1/orgs/{org_id}/approval-requests/{request_id}', { params: { path: { org_id: id, request_id } } })),
      onError: toast.bad,
      ...after,
    }),
    decide: useMutation({
      mutationFn: ({ request, decision, reason }: { request: Request; decision: 'approved' | 'changes_requested' | 'rejected'; reason?: string }) =>
        get(api.POST('/api/v1/orgs/{org_id}/approval-requests/{request_id}/decisions', {
          params: { path: { org_id: id, request_id: request.id } }, body: { decision, reason: reason || null, content_hash: request.content_hash },
        })),
      ...after,
    }),
  }
}

export function useComments(clipId: string) {
  const { id } = useWorkspace()
  const { queryKey } = commentsQuery(id, clipId)
  const after = { onSuccess: ({ items }: { items: Comment[] }) => void queryClient.setQueryData(queryKey, items) }
  const at = (comment_id: string) => ({ params: { path: { org_id: id, comment_id } } })
  return {
    add: useMutation({
      mutationFn: (body: { version: number; body: string; at_s?: number | null; parent_id?: string; mentions: string[]; visibility: Comment['visibility'] }) =>
        get(api.POST('/api/v1/orgs/{org_id}/clips/{clip_id}/comments', { params: { path: { org_id: id, clip_id: clipId } }, body })),
      ...after,
    }),
    resolve: useMutation({
      mutationFn: (c: Comment) => get(api.PATCH('/api/v1/orgs/{org_id}/comments/{comment_id}', { ...at(c.id), body: { resolved: !c.resolved_at } })),
      onError: toast.bad,
      ...after,
    }),
    remove: useMutation({
      mutationFn: (c: Comment) => get(api.DELETE('/api/v1/orgs/{org_id}/comments/{comment_id}', at(c.id))),
      onSuccess: () => queryClient.invalidateQueries({ queryKey }),
      onError: toast.bad,
    }),
  }
}
