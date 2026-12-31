import { useMutation } from '@tanstack/react-query'
import { api, get } from '@/api/client'
import { contentChanged, type Project } from '@/lib/content'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { fieldError, FormError, TextField, values } from '@/ui/Field'
import { toast } from '@/ui/toast'

export function AddLink({ project, onClose }: { project: Project; onClose: () => void }) {
  const { id } = useWorkspace()
  const add = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/orgs/{org_id}/links', { params: { path: { org_id: id } }, body: { project_id: project.id, url: v.url!.trim(), title: v.title?.trim() || null, options: {} } })),
    onSuccess: () => {
      toast.ok('Added. The video is downloaded next.')
      void contentChanged(id)
      onClose()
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
        <FormError error={add.error} shown={['url', 'title']} />
        <Button type="submit" look="primary" busy={add.isPending}>
          Add video
        </Button>
      </form>
    </Dialog>
  )
}
