import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { contentChanged, type Clip } from '@/lib/content'
import { duration, plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { fieldError, FormError, TextField } from '@/ui/Field'
import { toast } from '@/ui/toast'
import { titleOf } from './Clips'

/** One longer video out of the selected clips, in the order in which they were selected. */
export function JoinClips({ clips, onDone, onClose }: { clips: Clip[]; onDone: () => void; onClose: () => void }) {
  const { id } = useWorkspace()
  const [title, setTitle] = useState('')
  const join = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/clips/join', { params: { path: { org_id: id } }, body: { clip_ids: clips.map((c) => c.id), title: title.trim() || null } })),
    onSuccess: () => {
      toast.ok('The clips are being joined. The new clip is in the list.')
      void contentChanged(id)
      onDone()
    },
  })
  return (
    <Dialog title={`Join ${plural(clips.length, 'clip')}`} onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          join.mutate()
        }}
      >
        <p className="text-text-2">They become one new clip, in this order. The clips themselves stay as they are.</p>
        <ol className="grid list-inside list-decimal gap-1.5">
          {clips.map((c) => (
            <li key={c.id} className="break-words">{titleOf(c)} <span className="tabular text-text-3">{duration(c.duration_s)}</span></li>
          ))}
        </ol>
        <TextField label="Title" optional value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} hint="Empty: the title of the first clip, with “Best moments”." error={fieldError(join.error, 'title')} />
        <p className="text-sm text-text-3">Together: <span className="tabular">{duration(clips.reduce((sum, c) => sum + c.duration_s, 0))}</span>. Up to 20 minutes are possible.</p>
        <FormError error={join.error} />
        <Button look="primary" type="submit" busy={join.isPending}>Join them</Button>
      </form>
    </Dialog>
  )
}
