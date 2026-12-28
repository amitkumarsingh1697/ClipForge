import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearch } from '@tanstack/react-router'
import { Pencil } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { campaignQuery } from '@/lib/campaigns'
import { clipsQuery, projectQuery, sourcesQuery, STAGES, type Project } from '@/lib/content'
import { clientQuery } from '@/lib/data'
import { date } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { RightsNotice } from '@/pages/clients/Client'
import { ClientSwitcher } from '@/shell/ClientSwitcher'
import { Button } from '@/ui/Button'
import { Loaded, Page, Panel, Trail } from '@/ui/Page'
import { AddVideos } from './AddVideos'
import { ClipCard, ClipGrid } from './Clips'
import { ClipView } from './ClipView'
import { Pages } from './Pages'
import { ProjectForm } from './ProjectForm'
import { SourceRow } from './Sources'

function Content({ project }: { project: Project }) {
  const { id, can } = useWorkspace()
  const { clip, after } = useSearch({ from: '/inside/w/$slug/projects/$projectId' })
  const navigate = useNavigate({ from: '/w/$slug/projects/$projectId' })
  const sources = useQuery(sourcesQuery(id, { project_id: project.id, limit: 100 }))
  const clips = useQuery(clipsQuery(id, { project_id: project.id, limit: 48, cursor: after }))
  const client = useQuery(clientQuery(id, project.client_id)).data

  // When the search for moments ends, its clips are there
  const states = sources.data?.items.map((s) => `${s.id}${s.job?.status}`).join()
  const before = useRef(states)
  useEffect(() => {
    if (before.current !== undefined && before.current !== states) {
      for (const kind of ['clips', 'project', 'projects']) void queryClient.invalidateQueries({ queryKey: ['org', id, kind] })
    }
    before.current = states
  }, [states, id])
  const has = !!sources.data?.items.length
  return (
    <div className="grid gap-6">
      {client?.status === 'archived' ? (
        <p className="rounded-panel border border-line bg-surface-1 px-5 py-3.5 text-text-2">This client is archived, so no videos can be added.</p>
      ) : (
        can('sources.create') && sources.data && <AddVideos project={project} small={has} />
      )}
      {(has || !can('sources.create')) && (
        <Panel flush title="Videos">
          <Loaded query={sources}>
            {({ items }) =>
              items.length ? (
                <ul className="divide-y divide-line">
                  {items.map((s) => (
                    <SourceRow key={s.id} source={s} />
                  ))}
                </ul>
              ) : (
                <p className="p-5 text-text-3">There are no videos in this project yet.</p>
              )
            }
          </Loaded>
        </Panel>
      )}
      {!!clips.data?.items.length && (
        <section>
          <h2 className="mb-4 text-lg">Clips</h2>
          <ClipGrid>
            {clips.data.items.map((c) => (
              <ClipCard key={c.id} clip={c} />
            ))}
          </ClipGrid>
          <Pages after={after} next={clips.data.next_cursor} go={(cursor) => void navigate({ search: { after: cursor } })} />
        </section>
      )}
      {clip && <ClipView key={clip} clipId={clip} onClose={() => void navigate({ search: (s) => ({ ...s, clip: undefined }), resetScroll: false })} />}
    </div>
  )
}

function About({ project: p }: { project: Project }) {
  const { id, slug, org } = useWorkspace()
  const campaign = useQuery({ ...campaignQuery(id, p.campaign_id ?? ''), enabled: !!p.campaign_id }).data
  return (
    <>
      {STAGES[p.stage]}{p.due_at && `, due ${date(p.due_at, org.timezone)}`}{p.owner && `, led by ${p.owner.name}`}
      {campaign && <>, part of <Link to="/w/$slug/campaigns/$campaignId" params={{ slug, campaignId: campaign.id }} className="underline hover:text-text">{campaign.name}</Link></>}
    </>
  )
}

export function ProjectPage() {
  const { id, slug, can } = useWorkspace()
  const { projectId } = useParams({ from: '/inside/w/$slug/projects/$projectId' })
  const project = useQuery(projectQuery(id, projectId))
  const [editing, setEditing] = useState(false)
  return (
    <Loaded query={project}>
      {(p) => (
        <Page
          title={p.name}
          about={<About project={p} />}
          actions={
            can('sources.create') && (
              <Button icon={Pencil} onClick={() => setEditing(true)}>
                Edit project
              </Button>
            )
          }
          above={
            <Trail>
              <Link to="/w/$slug/projects" params={{ slug }}>Content Studio</Link>
              <span aria-hidden>/</span>
              <span className="ml-1"><ClientSwitcher clientId={p.client_id} /></span>
            </Trail>
          }
        >
          <RightsNotice clientId={p.client_id} />
          <Content project={p} />
          {editing && <ProjectForm project={p} onClose={() => setEditing(false)} />}
        </Page>
      )}
    </Loaded>
  )
}
