import { useMutation } from '@tanstack/react-query'
import { api, get } from '@/api/client'
import { contentChanged } from '@/lib/content'
import { useWorkspace } from '@/lib/session'
import { toast } from '@/ui/toast'

export function useJob() {
  const { id } = useWorkspace()
  const path = (job_id: string) => ({ params: { path: { org_id: id, job_id } } })
  const after = { onSuccess: () => contentChanged(id), onError: toast.bad }
  return {
    stop: useMutation({ mutationFn: (job: string) => get(api.POST('/api/v1/orgs/{org_id}/jobs/{job_id}/cancel', path(job))), ...after }),
    retry: useMutation({ mutationFn: (job: string) => get(api.POST('/api/v1/orgs/{org_id}/jobs/{job_id}/retry', path(job))), ...after }),
  }
}

export function useDeleteClips(onDone: () => void) {
  const { id } = useWorkspace()
  return useMutation({
    mutationFn: async (ids: string[]) => {
      // One at a time: if one is refused, the ones before it are deleted, and the lists show what is left
      for (const clip_id of ids) await get(api.DELETE('/api/v1/orgs/{org_id}/clips/{clip_id}', { params: { path: { org_id: id, clip_id } } }))
    },
    onSuccess: (_, ids) => {
      toast.ok(ids.length === 1 ? 'The clip was deleted.' : `${ids.length} clips were deleted.`)
      onDone()
    },
    onSettled: () => contentChanged(id),
  })
}
