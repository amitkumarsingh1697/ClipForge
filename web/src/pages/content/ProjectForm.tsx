import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { brandsQuery, contentChanged, MANUAL_STAGES, projectQuery, STAGES, templatesQuery, type Project } from '@/lib/content'
import { campaignsQuery, type Campaign } from '@/lib/campaigns'
import { clientsQuery, peopleQuery } from '@/lib/data'
import { dayOf, endOfDay } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { fieldError, FormError, Select, TextField } from '@/ui/Field'
import { toast } from '@/ui/toast'
import { OptionFields, readOptions } from './OptionFields'

function TemplateOptions({ templates }: { templates: Schemas['TemplateOut'][] }) {
  const own = templates.filter((t) => !t.built_in)
  const list = (found: typeof own) => found.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)
  if (!own.length) return list(templates)
  return (
    <>
      <optgroup label="Your templates">{list(own)}</optgroup>
      <optgroup label="From ClipForge">{list(templates.filter((t) => t.built_in))}</optgroup>
    </>
  )
}

/** Creates a project, or changes `project`. */
export function ProjectForm({ project, clientId, campaign, onClose }: { project?: Project; clientId?: string; campaign?: Campaign; onClose: () => void }) {
  const { id, slug, org } = useWorkspace()
  const navigate = useNavigate()
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [chosen, setChosen] = useState(clientId ?? project?.client_id ?? '')
  const client = chosen || clients[0]?.id || ''
  const brands = useQuery({ ...brandsQuery(id, client), enabled: !!client && !project })
  const people = useQuery({ ...peopleQuery(id, client), enabled: !!client }).data
  const campaigns = useQuery({ ...campaignsQuery(id, { client_id: client, limit: 100 }), enabled: !!client }).data?.items
  const templates = useQuery({ ...templatesQuery(id, client), enabled: !!client }).data ?? []
  const [template, setTemplate] = useState('')
  const start = templates.find((t) => t.id === template)
  const belongs = campaign?.id ?? project?.campaign_id ?? ''
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const due = String(form.get('due') ?? '')
      const same = {
        name: String(form.get('name')),
        stage: (form.get('stage') ?? 'production') as Schemas['NewProject']['stage'],
        due_at: endOfDay(due, org.timezone),
        owner_id: String(form.get('owner') ?? '') || null,
        campaign_id: String(form.get('campaign') ?? '') || null,
        options: readOptions(form),
      }
      if (!project) return get(api.POST('/api/v1/orgs/{org_id}/projects', { params: { path: { org_id: id } }, body: { ...same, brand_id: String(form.get('brand')) } }))
      const { stage, ...rest } = same
      return get(api.PATCH('/api/v1/orgs/{org_id}/projects/{project_id}', {
        params: { path: { org_id: id, project_id: project.id } }, body: form.has('stage') ? { ...rest, stage } : rest,
      }))
    },
    onSuccess: async (saved) => {
      queryClient.setQueryData(projectQuery(id, saved.id).queryKey, saved)
      void contentChanged(id)
      if (project) toast.ok('Project saved.')
      else await navigate({ to: '/w/$slug/projects/$projectId', params: { slug, projectId: saved.id } })
      onClose()
    },
  })
  const noBrand = !project && !!client && brands.data?.length === 0
  return (
    <Dialog wide title={project ? 'Edit project' : 'New project'} onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e: FormEvent<HTMLFormElement>) => {
          e.preventDefault()
          save.mutate(new FormData(e.currentTarget))
        }}
      >
        {!project && (
          <div className="grid gap-5 sm:grid-cols-2">
            <Select label="Client" value={client} onChange={(e) => setChosen(e.target.value)} required disabled={!!campaign}>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </Select>
            <Select label="Brand" name="brand" key={client} required disabled={!brands.data?.length}>
              {brands.data?.map((b) => (
                <option key={b.id} value={b.id}>{b.name}</option>
              ))}
            </Select>
          </div>
        )}
        {noBrand && (
          <p className="rounded-control border border-warning/40 bg-warning/6 px-4 py-3">
            This client has no brand yet.{' '}
            <Link to="/w/$slug/clients/$clientId/brands" params={{ slug, clientId: client }} onClick={onClose} className="font-medium text-accent-text underline">
              Create one first
            </Link>
          </p>
        )}
        <TextField label="Project name" name="name" defaultValue={project?.name} required maxLength={80} error={fieldError(save.error, 'name')} />
        <div className="grid gap-5 sm:grid-cols-2">
          <TextField label="Due" name="due" type="date" defaultValue={dayOf(project?.due_at, org.timezone)} optional />
          {(!project || (MANUAL_STAGES as readonly string[]).includes(project.stage)) && (
            <Select label="Stage" name="stage" defaultValue={project?.stage ?? 'production'}>
              {MANUAL_STAGES.map((s) => (
                <option key={s} value={s}>{STAGES[s]}</option>
              ))}
            </Select>
          )}
          {/* A new key when the lists arrive, because the choice is set only once */}
          <Select key={`people ${client} ${!!people}`} label="Led by" name="owner" defaultValue={project?.owner?.id ?? ''}>
            <option value="">Nobody yet</option>
            {people?.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
            {people && project?.owner && !people.some((p) => p.id === project.owner!.id) && <option value={project.owner.id}>{project.owner.name}</option>}
          </Select>
          <Select key={`campaign ${client} ${!!campaigns}`} label="Campaign" name="campaign" defaultValue={belongs}>
            <option value="">None</option>
            {campaigns?.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
            {campaigns && project?.campaign_id && !campaigns.some((c) => c.id === project.campaign_id) && <option value={project.campaign_id}>An archived campaign</option>}
          </Select>
        </div>
        <Select label="Start from a template" value={template} onChange={(e) => setTemplate(e.target.value)} hint={start?.about || 'It fills in the choices below. Colours, logo and captions stay those of the brand.'}>
          <option value="">{project ? 'Keep the choices of this project' : 'No template'}</option>
          <TemplateOptions templates={templates} />
        </Select>
        <OptionFields key={template} options={start?.options ?? project?.options ?? {}} />
        {project && <p className="text-sm text-text-3">These choices count for videos that you add from now on.</p>}
        <FormError error={save.error} shown={['name']} />
        <Button type="submit" look="primary" busy={save.isPending} disabled={!project && !brands.data?.length}>
          {project ? 'Save project' : 'Create project'}
        </Button>
      </form>
    </Dialog>
  )
}
