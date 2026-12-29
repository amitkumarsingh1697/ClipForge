import { useMutation, useQuery } from '@tanstack/react-query'
import { Lightbulb } from 'lucide-react'
import { api, get } from '@/api/client'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { textsQuery } from '@/lib/texts'
import { Button } from '@/ui/Button'
import { FormError } from '@/ui/Field'

type Field = 'hook' | 'title' | 'caption'
const GROUPS = [['hooks', 'Hooks', 'hook'], ['titles', 'Titles', 'title'], ['descriptions', 'Texts for posts', 'caption']] as const

/** Other hooks and titles from the AI. Pressing one fills it in; nothing is saved until the person does that. */
export function Ideas({ clipId, use, hooks }: { clipId: string; use: (field: Field, text: string) => void; hooks: boolean }) {
  const { id } = useWorkspace()
  const query = textsQuery(id, clipId)
  const ideas = useQuery(query).data?.find((t) => t.kind === 'ideas')
  const ask = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/clips/{clip_id}/texts', { params: { path: { org_id: id, clip_id: clipId } }, body: { kind: 'ideas', title: '', body: '' } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: query.queryKey }),
  })
  const busy = ask.isPending || ideas?.status === 'writing'
  return (
    <section aria-label="Ideas" className="grid gap-4 rounded-control border border-line bg-canvas p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-text-2">{ideas?.status === 'ready' ? 'Press an idea to use it.' : 'The AI can suggest other hooks and titles.'}</p>
        <Button icon={Lightbulb} busy={busy} onClick={() => ask.mutate()}>{ideas ? 'Other ideas' : 'Suggest ideas'}</Button>
      </div>
      {ideas?.status === 'failed' && <p className="text-danger">{ideas.error}</p>}
      <FormError error={ask.error} />
      {ideas?.status === 'ready' && GROUPS.filter(([, , field]) => hooks || field !== 'hook').map(([key, label, field]) => (
        <div key={key} className="grid gap-2">
          <h3 className="text-sm font-medium">{label}</h3>
          <ul className="flex flex-wrap gap-2">
            {ideas.ideas[key]?.map((text) => (
              <li key={text}>
                <button type="button" onClick={() => use(field, text)} className="rounded-control border border-line-strong px-3 py-1.5 text-left break-words hover:bg-surface-2">{text}</button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  )
}
