import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { brandsQuery, CAPTIONS, contentChanged, FORMATS, LANGUAGES, MANUAL_STAGES, projectQuery, RANKINGS, STAGES, SWITCHES, type Format, type Options, type Project, type Switch } from '@/lib/content'
import { campaignsQuery, type Campaign } from '@/lib/campaigns'
import { clientsQuery, peopleQuery } from '@/lib/data'
import { dayOf, endOfDay } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select, TextField } from '@/ui/Field'
import { toast } from '@/ui/toast'

/** Only what was changed is sent. Everything else stays the engine's or the brand's choice. */
function readOptions(form: FormData): Options {
  const text = (name: string) => String(form.get(name) ?? '')
  const out: Options = {}
  if (text('clips')) out.clips = Number(text('clips'))
  if (text('clip_seconds')) out.clip_seconds = Number(text('clip_seconds'))
  if (text('caption_style')) out.caption_style = text('caption_style') as Options['caption_style']
  if (text('ranking')) out.ranking = text('ranking') as Options['ranking']
  if (text('spoken_language')) out.spoken_language = text('spoken_language') as Options['spoken_language']
  if (text('captions_language')) out.captions_language = text('captions_language') as Options['captions_language']
  const formats = form.getAll('format') as Format[]
  if (formats.length) out.formats = formats
  for (const key of Object.keys(SWITCHES) as Switch[]) if (text(key)) out[key] = text(key) === 'on'
  return out
}

const Languages = () => LANGUAGES.map(([code, name]) => <option key={code} value={code}>{name}</option>)

function OptionFields({ options }: { options: Options }) {
  return (
    <div className="grid gap-5">
      <div className="grid gap-5 sm:grid-cols-2">
        <TextField label="Clips per video" name="clips" type="number" min={1} max={10} defaultValue={options.clips ?? ''} placeholder="Automatic" hint="1 to 10" />
        <TextField label="Seconds per clip" name="clip_seconds" type="number" min={15} max={300} defaultValue={options.clip_seconds ?? ''} placeholder="Automatic" hint="15 to 300" />
        <Select label="What to look for" name="ranking" defaultValue={options.ranking ?? ''} hint="Used when AI helps to choose.">
          <option value="">As in the brand</option>
          {Object.entries(RANKINGS).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </Select>
        <Select label="Spoken language" name="spoken_language" defaultValue={options.spoken_language ?? ''}>
          <option value="">Recognise it</option>
          <Languages />
        </Select>
        <Select label="Language of the captions" name="captions_language" defaultValue={options.captions_language ?? ''} hint="Another language needs an AI provider.">
          <option value="">As it is spoken</option>
          <Languages />
        </Select>
      </div>
      <details className="group rounded-control border border-line">
        <summary className="px-4 py-2.5 font-medium">Shapes and effects</summary>
        <div className="grid gap-5 border-t border-line p-4">
          <fieldset>
            <legend className="mb-2.5 font-medium">Shapes</legend>
            <div className="grid gap-2.5 sm:grid-cols-2">
              {(Object.keys(FORMATS) as Format[]).map((f) => (
                <Checkbox key={f} name="format" value={f} defaultChecked={options.formats?.includes(f)} label={FORMATS[f]} />
              ))}
            </div>
            <p className="mt-2 text-sm text-text-3">Choose none to use the shapes of the brand.</p>
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-2">
            <Select label="Look of the captions" name="caption_style" defaultValue={options.caption_style ?? ''}>
              <option value="">As in the brand</option>
              {Object.entries(CAPTIONS).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </Select>
            {(Object.keys(SWITCHES) as Switch[]).map((key) => (
              <Select key={key} label={SWITCHES[key]} name={key} defaultValue={options[key] == null ? '' : options[key] ? 'on' : 'off'}>
                <option value="">Automatic</option>
                <option value="on">On</option>
                <option value="off">Off</option>
              </Select>
            ))}
          </div>
        </div>
      </details>
    </div>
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
        <OptionFields options={project?.options ?? {}} />
        {project && <p className="text-sm text-text-3">These choices count for videos that you add from now on.</p>}
        <FormError error={save.error} shown={['name']} />
        <Button type="submit" look="primary" busy={save.isPending} disabled={!project && !brands.data?.length}>
          {project ? 'Save project' : 'Create project'}
        </Button>
      </form>
    </Dialog>
  )
}
