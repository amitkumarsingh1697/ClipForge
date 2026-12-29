import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { Clapperboard, Columns3, LayoutTemplate, List, Plus } from 'lucide-react'
import { useState } from 'react'
import { projectsQuery, STAGES, type Project } from '@/lib/content'
import { clientsQuery } from '@/lib/data'
import { ago, date, isPast, plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { useClientId } from '@/pages/clients/Client'
import { Button } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Choice, Filter } from '@/ui/Filter'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'
import { SearchBox } from '@/ui/Search'
import { Board } from './Board'
import { ClientName } from './ClientName'
import { Pages } from './Pages'
import { ProjectForm } from './ProjectForm'
import { Templates } from './Templates'

export function ProjectRow({ project: p, showClient }: { project: Project; showClient: boolean }) {
  const { slug, org } = useWorkspace()
  const late = p.due_at && isPast(p.due_at) && p.stage !== 'published' && p.stage !== 'archived'
  return (
    <li>
      <Link
        to="/w/$slug/projects/$projectId"
        params={{ slug, projectId: p.id }}
        className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-1 px-5 py-3.5 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px] md:grid-cols-[minmax(0,1fr)_9rem_10rem_9rem]"
      >
        <span className="min-w-0">
          <span className="block truncate font-medium">{p.name}</span>
          <span className="block truncate text-sm text-text-3">{showClient ? <ClientName clientId={p.client_id} /> : p.owner ? `Led by ${p.owner.name}` : `Created ${ago(p.created_at)}`}</span>
        </span>
        <span className="text-text-2 max-md:text-right">{STAGES[p.stage]}</span>
        <span className="tabular text-sm text-text-2">{plural(p.videos, 'video')}, {p.clips_ready === p.clips ? plural(p.clips, 'clip') : `${p.clips_ready} of ${plural(p.clips, 'clip')}`}</span>
        <span className={cx('text-sm max-md:text-right', late ? 'text-danger' : 'text-text-3')}>{p.due_at ? `${late ? 'Was due' : 'Due'} ${date(p.due_at, org.timezone)}` : 'No due date'}</span>
      </Link>
    </li>
  )
}

/** The projects of one client, inside its page. */
export function ClientProjects() {
  const { id, can } = useWorkspace()
  const clientId = useClientId()
  const projects = useQuery(projectsQuery(id, { client_id: clientId, limit: 100 }))
  const [adding, setAdding] = useState(false)
  const add = can('sources.create') && (
    <Button look="primary" icon={Plus} onClick={() => setAdding(true)}>
      New project
    </Button>
  )
  return (
    <>
      <Loaded query={projects}>
        {({ items }) =>
          items.length ? (
            <Panel flush title="Projects" action={add}>
              <ul className="divide-y divide-line">
                {items.map((p) => (
                  <ProjectRow key={p.id} project={p} showClient={false} />
                ))}
              </ul>
            </Panel>
          ) : (
            <Panel flush>
              <Empty icon={Clapperboard} title="No projects yet" action={add}>
                A project is one piece of work, such as a podcast episode or a month of posts. Its videos become clips in the look of its brand.
              </Empty>
            </Panel>
          )
        }
      </Loaded>
      {adding && <ProjectForm clientId={clientId} onClose={() => setAdding(false)} />}
    </>
  )
}

export function Projects() {
  const { id, can } = useWorkspace()
  const search = useSearch({ from: '/inside/w/$slug/projects' })
  const navigate = useNavigate({ from: '/w/$slug/projects' })
  const { view, client, stage, q, after } = search
  const board = view === 'board'
  const projects = useQuery({ ...projectsQuery(id, { client_id: client, stage, q, cursor: after, limit: 50 }), enabled: !board })
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [adding, setAdding] = useState(false)
  const [templates, setTemplates] = useState(false)
  const set = (values: Partial<typeof search>) => void navigate({ search: (s) => ({ ...s, after: undefined, ...values }), replace: 'q' in values })
  const filtered = !!(client || stage || q)
  const add = can('sources.create') && clients.length > 0 && (
    <Button look="primary" icon={Plus} onClick={() => setAdding(true)}>
      New project
    </Button>
  )
  return (
    <Page wide={board} title="Content Studio" about="Projects turn long videos into clips, in the look of the client's brand." actions={<>{can('sources.create') && <Button icon={LayoutTemplate} onClick={() => setTemplates(true)}>Templates</Button>}{add}</>}>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox label="Find a project" value={q ?? ''} onFind={(text) => set({ q: text || undefined })} />
        <Filter label="Client" value={client ?? ''} onChange={(v) => set({ client: v || undefined })}>
          <option value="">All clients</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </Filter>
        {!board && <Filter label="Stage" value={stage ?? ''} onChange={(v) => set({ stage: (v || undefined) as typeof stage })}>
          <option value="">All stages</option>
          {Object.entries(STAGES).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </Filter>}
        <div className="sm:ml-auto">
          <Choice
            label="View"
            value={board ? 'board' : 'list'}
            options={[{ value: 'list', label: <List size={16} aria-hidden />, name: 'List' }, { value: 'board', label: <Columns3 size={16} aria-hidden />, name: 'Board' }]}
            onChange={(v) => set({ view: v === 'board' ? v : undefined, stage: undefined })}
          />
        </div>
      </div>
      {board ? <Board client={client} q={q} /> : <Panel flush>
        <Loaded query={projects}>
          {({ items, next_cursor }) =>
            items.length ? (
              <>
                <ul className="divide-y divide-line">
                  {items.map((p) => (
                    <ProjectRow key={p.id} project={p} showClient />
                  ))}
                </ul>
                <Pages after={after} next={next_cursor} go={(cursor) => void navigate({ search: (s) => ({ ...s, after: cursor }) })} />
              </>
            ) : filtered ? (
              <Empty icon={Clapperboard} title="No project matches" action={<Button onClick={() => set({ client: undefined, stage: undefined, q: undefined })}>Clear filters</Button>} />
            ) : (
              <Empty icon={Clapperboard} title="No projects yet" action={add}>
                {clients.length ? 'Create a project, then upload a long video. ClipForge finds its best moments and makes the clips.' : 'First add a client and their brand. Projects belong to a client.'}
              </Empty>
            )
          }
        </Loaded>
      </Panel>}
      {adding && <ProjectForm clientId={client} onClose={() => setAdding(false)} />}
      {templates && <Templates onClose={() => setTemplates(false)} />}
    </Page>
  )
}
