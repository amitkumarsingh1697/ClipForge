import { useMutation, useQuery } from '@tanstack/react-query'
import { api, get, type Schemas } from '@/api/client'
import { clipQuery, contentChanged, type Clip } from '@/lib/content'
import { peopleQuery } from '@/lib/data'
import { date, dayOf, endOfDay } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Select, TextField } from '@/ui/Field'
import { toast } from '@/ui/toast'

/** Who does this clip, and until when. Saved as soon as something is chosen. */
export function Assign({ clip }: { clip: Clip }) {
  const { id, org, can } = useWorkspace()
  const people = useQuery(peopleQuery(id, clip.client_id)).data ?? []
  const save = useMutation({
    mutationFn: (body: Schemas['Assignment']) =>
      get(api.PUT('/api/v1/orgs/{org_id}/clips/{clip_id}/assignee', { params: { path: { org_id: id, clip_id: clip.id } }, body })),
    onSuccess: (now) => {
      queryClient.setQueryData(clipQuery(id, clip.id).queryKey, now)
      toast.ok('Saved.')
    },
    onError: toast.bad,
    onSettled: () => contentChanged(id),
  })
  if (!can('clips.edit')) {
    return clip.assignee ? <p className="text-text-2">Given to {clip.assignee.name}{clip.due_at && `, due ${date(clip.due_at, org.timezone)}`}</p> : null
  }
  const gone = clip.assignee && !people.some((p) => p.id === clip.assignee!.id)
  return (
    <div className="grid grid-cols-2 gap-3">
      <Select label="Given to" value={clip.assignee?.id ?? ''} disabled={save.isPending} onChange={(e) => save.mutate({ member_id: e.target.value || null })}>
        <option value="">Nobody yet</option>
        {people.map((p) => (
          <option key={p.id} value={p.id}>{p.name}</option>
        ))}
        {gone && <option value={clip.assignee!.id}>{clip.assignee!.name}</option>}
      </Select>
      <TextField
        key={clip.due_at}
        label="Due"
        type="date"
        defaultValue={dayOf(clip.due_at, org.timezone)}
        // While a date is typed, half of it already counts as a change
        onBlur={(e) => e.target.value !== dayOf(clip.due_at, org.timezone) && e.target.validity.valid && save.mutate({ due_at: endOfDay(e.target.value, org.timezone) })}
      />
    </div>
  )
}
