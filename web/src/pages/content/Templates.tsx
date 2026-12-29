import { useMutation, useQuery } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { RANKINGS, templatesQuery } from '@/lib/content'
import { clientsQuery } from '@/lib/data'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button, IconButton } from '@/ui/Button'
import { Confirm, Dialog } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextField } from '@/ui/Field'
import { Loaded } from '@/ui/Page'
import { toast } from '@/ui/toast'
import { OptionFields, readOptions } from './OptionFields'

type Template = Schemas['TemplateOut']

function Form({ template, onDone }: { template?: Template; onDone: () => void }) {
  const { id } = useWorkspace()
  const clients = useQuery(clientsQuery(id)).data
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const body: Schemas['NewTemplate'] = {
        name: String(form.get('name')), about: String(form.get('about')), client_id: String(form.get('client')) || null, options: readOptions(form),
      }
      return template
        ? get(api.PUT('/api/v1/orgs/{org_id}/templates/{template_id}', { params: { path: { org_id: id, template_id: template.id } }, body }))
        : get(api.POST('/api/v1/orgs/{org_id}/templates', { params: { path: { org_id: id } }, body }))
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['org', id, 'templates'] })
      toast.ok('Template saved.')
      onDone()
    },
  })
  return (
    <form
      className="grid gap-5"
      onSubmit={(e: FormEvent<HTMLFormElement>) => {
        e.preventDefault()
        save.mutate(new FormData(e.currentTarget))
      }}
    >
      <div className="grid gap-5 sm:grid-cols-2">
        <TextField label="Template name" name="name" defaultValue={template?.name} required maxLength={80} error={fieldError(save.error, 'name')} />
        <Select key={String(!!clients)} label="For" name="client" defaultValue={template?.client_id ?? ''}>
          <option value="">All clients</option>
          {clients?.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </Select>
      </div>
      <TextField label="What it is for" name="about" defaultValue={template?.about} maxLength={200} optional />
      <OptionFields options={template?.options ?? {}} />
      <FormError error={save.error} shown={['name']} />
      <div className="flex gap-2">
        <Button type="submit" look="primary" busy={save.isPending}>Save template</Button>
        <Button onClick={onDone}>Back</Button>
      </div>
    </form>
  )
}

function inWords({ options: o }: Template): string {
  return [o.clips && `${o.clips} ${o.clips === 1 ? 'clip' : 'clips'}`, o.clip_seconds && `about ${o.clip_seconds} s each`, o.ranking && RANKINGS[o.ranking].toLowerCase()].filter(Boolean).join(', ')
}

/** Ready choices for projects: the workspace's own, and those that come with ClipForge. */
export function Templates({ onClose }: { onClose: () => void }) {
  const { id, can } = useWorkspace()
  const templates = useQuery(templatesQuery(id))
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [open, setOpen] = useState<Template | 'new' | null>(null)
  const [removing, setRemoving] = useState<Template | null>(null)
  const manage = can('brands.manage')
  const remove = useMutation({
    mutationFn: (t: Template) => get(api.DELETE('/api/v1/orgs/{org_id}/templates/{template_id}', { params: { path: { org_id: id, template_id: t.id } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['org', id, 'templates'] })
      setRemoving(null)
    },
  })
  return (
    <Dialog wide title={open === 'new' ? 'New template' : open ? 'Edit template' : 'Templates'} onClose={onClose}>
      {open ? (
        <Form template={open === 'new' ? undefined : open} onDone={() => setOpen(null)} />
      ) : (
        <div className="grid gap-5">
          <p className="text-text-2">A project can start from a template. It takes a copy, so changing a template later does not change the project.</p>
          <Loaded query={templates}>
            {(items) => (
              <ul className="divide-y divide-line rounded-control border border-line">
                {items.map((t) => (
                  <li key={t.id} className="flex items-center gap-3 px-4 py-3">
                    <div className="min-w-0 grow">
                      <p className="break-words"><span className="font-medium">{t.name}</span> <span className="text-sm text-text-3">{t.built_in ? 'From ClipForge' : t.client_id ? (clients.find((c) => c.id === t.client_id)?.name ?? 'One client') : 'All clients'}</span></p>
                      <p className="text-sm text-text-2">{[t.about, inWords(t)].filter(Boolean).join(' ')}</p>
                    </div>
                    {manage && !t.built_in && (
                      <>
                        <IconButton icon={Pencil} label={`Edit ${t.name}`} onClick={() => setOpen(t)} />
                        <IconButton icon={Trash2} label={`Delete ${t.name}`} onClick={() => setRemoving(t)} />
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Loaded>
          {manage && <Button look="primary" icon={Plus} onClick={() => setOpen('new')} className="justify-self-start">New template</Button>}
        </div>
      )}
      {removing && (
        <Confirm title="Delete this template?" action="Delete" busy={remove.isPending} error={remove.error} onConfirm={() => remove.mutate(removing)} onClose={() => setRemoving(null)}>
          Projects that started from “{removing.name}” keep their choices.
        </Confirm>
      )}
    </Dialog>
  )
}
