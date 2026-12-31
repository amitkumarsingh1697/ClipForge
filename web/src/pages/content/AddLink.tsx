import { useMutation } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { contentChanged, type Project } from '@/lib/content'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, TextField, values } from '@/ui/Field'
import { toast } from '@/ui/toast'

export function AddLink({ project, onClose }: { project: Project; onClose: () => void }) {
  const { id, slug } = useWorkspace()
  const navigate = useNavigate()
  const [live, setLive] = useState(false)
  const [text, setText] = useState(false)
  const add = useMutation({
    mutationFn: (v: Record<string, string>) => {
      const params = { path: { org_id: id } }
      const body = { project_id: project.id, url: v.url!.trim(), title: v.title?.trim() || null, options: {} }
      if (!live) return get(api.POST('/api/v1/orgs/{org_id}/links', { params, body }))
      const words = (v.listen_for ?? '').split(',').map((w) => w.trim()).filter(Boolean)
      return get(api.POST('/api/v1/orgs/{org_id}/live', { params, body: { ...body, pick_first: !!v.pick_first, live_transcript: text, listen_for: text ? words : [] } }))
    },
    onSuccess: (made) => {
      void contentChanged(id)
      onClose()
      if (made.live) void navigate({ to: '/w/$slug/projects/$projectId/live/$sourceId', params: { slug, projectId: project.id, sourceId: made.id } })
      else toast.ok('Added. The video is downloaded next.')
    },
  })
  return (
    <Dialog title="Add a video from a link" onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          add.mutate(values(e.currentTarget))
        }}
      >
        <TextField label="Link" name="url" type="url" inputMode="url" pattern="https?://.+" maxLength={2000} required autoComplete="off" hint="One video on YouTube, Twitch or another site. Use only videos that your client owns or may use." error={fieldError(add.error, 'url')} />
        <TextField label="Title" name="title" optional maxLength={100} hint="Empty: the title it has there." error={fieldError(add.error, 'title')} />
        <Checkbox label="It is live now" hint="ClipForge watches the stream and saves its best moments while it runs." checked={live} onChange={(e) => setLive(e.target.checked)} />
        {live && (
          <div className="grid gap-4 border-l-2 border-line pl-4">
            <Checkbox label="I choose the moments" hint="Off: each one becomes a clip at once." name="pick_first" defaultChecked />
            <Checkbox label="Write down what is said" hint="Needs more of the server." checked={text} onChange={(e) => setText(e.target.checked)} />
            {text && <TextField label="Words to listen for" name="listen_for" optional maxLength={400} autoComplete="off" hint="With commas between them. A moment is saved when one is said." error={fieldError(add.error, 'listen_for')} />}
          </div>
        )}
        <FormError error={add.error} shown={['url', 'title', 'listen_for']} />
        <Button type="submit" look="primary" busy={add.isPending}>
          {live ? 'Start watching' : 'Add video'}
        </Button>
      </form>
    </Dialog>
  )
}
