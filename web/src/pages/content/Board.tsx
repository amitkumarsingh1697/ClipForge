import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { MoveRight } from 'lucide-react'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { contentChanged, MANUAL_STAGES, projectsQuery, STAGES, type Project } from '@/lib/content'
import { date, isPast, plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { IconButton } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Menu, MenuItem, MenuLabel } from '@/ui/Menu'
import { Failure, Skeleton } from '@/ui/Page'
import { toast } from '@/ui/toast'
import { ClientName } from './ClientName'

type Stage = Project['stage']
type Manual = (typeof MANUAL_STAGES)[number]
const COLUMNS = (Object.keys(STAGES) as Stage[]).filter((s) => s !== 'archived')
/** Only these can be chosen by hand. The others follow from reviews and publishing. */
const byHand = (s: Stage): s is Manual => (MANUAL_STAGES as readonly string[]).includes(s)
/** A project whose clips are in review goes where its clips go. It can only be archived. */
const choices = (s: Stage) => (byHand(s) ? MANUAL_STAGES.filter((m) => m !== s) : (['archived'] as const))
const FEW = 25

function Card({ project: p, onMove }: { project: Project; onMove?: (project: Project, to: Manual) => void }) {
  const { slug, org } = useWorkspace()
  const late = p.due_at && isPast(p.due_at) && p.stage !== 'published'
  return (
    // The menu on the card does the same for the keyboard and for touch
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <li
      draggable={!!onMove && byHand(p.stage)}
      onDragStart={(e) => {
        e.dataTransfer.setData('text/clipforge-project', JSON.stringify({ id: p.id, stage: p.stage }))
        e.dataTransfer.effectAllowed = 'move'
      }}
      className={cx('relative rounded-control border border-line bg-surface-2 p-3 shadow-edge transition-colors hover:border-line-strong', onMove && byHand(p.stage) && 'cursor-grab')}
    >
      <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId: p.id }} draggable={false} className="grid gap-1.5 after:absolute after:inset-0">
        <span className={cx('line-clamp-2 font-medium break-words', onMove && 'pr-8')}>{p.name}</span>
        <span className="flex text-sm text-text-2"><ClientName clientId={p.client_id} /></span>
        <span className="tabular text-sm text-text-2">{p.clips_ready === p.clips ? plural(p.clips, 'clip') : `${p.clips_ready} of ${plural(p.clips, 'clip')}`}{p.owner && `, ${p.owner.name}`}</span>
        {p.due_at && <span className={cx('text-sm', late ? 'text-danger' : 'text-text-2')}>{late ? 'Was due' : 'Due'} {date(p.due_at, org.timezone)}</span>}
      </Link>
      {onMove && (
        <div className="absolute top-1.5 right-1.5 z-10">
          <Menu trigger={<IconButton icon={MoveRight} label={`Move ${p.name}`} className="size-8!" />}>
            <MenuLabel>Move to</MenuLabel>
            {choices(p.stage).map((s) => (
              <MenuItem key={s} onSelect={() => onMove(p, s)}>{STAGES[s]}</MenuItem>
            ))}
          </Menu>
        </div>
      )}
    </li>
  )
}

function Column({ stage, client, q, onMove }: { stage: Stage; client?: string; q?: string; onMove?: (project: Pick<Project, 'id' | 'stage'>, to: Manual) => void }) {
  const { id, slug } = useWorkspace()
  const [over, setOver] = useState(false)
  const projects = useQuery(projectsQuery(id, { stage, client_id: client, q, sort: 'due', limit: FEW }))
  const items = projects.data?.items ?? []
  const open = byHand(stage) && !!onMove
  return (
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <section
      aria-label={STAGES[stage]}
      onDragOver={(e) => {
        if (!open || !e.dataTransfer.types.includes('text/clipforge-project')) return
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node | null) && setOver(false)}
      onDrop={(e) => {
        setOver(false)
        const data = e.dataTransfer.getData('text/clipforge-project')
        if (!open || !data) return
        e.preventDefault()
        const moved = JSON.parse(data) as Pick<Project, 'id' | 'stage'>
        if (moved.stage !== stage) onMove(moved, stage)
      }}
      className={cx('flex w-64 shrink-0 flex-col rounded-panel border bg-surface-1', over ? 'border-accent-text' : 'border-line')}
    >
      <h2 className="flex items-center justify-between px-3 py-2.5 font-sans text-base font-medium">
        {STAGES[stage]}
        <span className="tabular text-sm text-text-2">{projects.data && `${items.length}${projects.data.next_cursor ? '+' : ''}`}</span>
      </h2>
      {projects.error ? <Failure error={projects.error} retry={() => void projects.refetch()} /> : !projects.data ? <Skeleton rows={2} className="h-20" /> : (
        <ul className="grid gap-2 px-2 pb-2">
          {items.map((p) => (
            <Card key={p.id} project={p} onMove={onMove} />
          ))}
        </ul>
      )}
      {projects.data?.next_cursor && (
        <Link to="/w/$slug/projects" params={{ slug }} search={{ stage, client, q }} className="px-3 pb-3 text-sm text-accent-text underline">Show all</Link>
      )}
    </section>
  )
}

export function Board({ client, q }: { client?: string; q?: string }) {
  const { id, can } = useWorkspace()
  const move = useMutation({
    mutationFn: ({ project, to }: { project: Pick<Project, 'id'>; to: Manual }) =>
      get(api.PATCH('/api/v1/orgs/{org_id}/projects/{project_id}', { params: { path: { org_id: id, project_id: project.id } }, body: { stage: to } })),
    onSuccess: (p) => toast.ok(`${p.name} is now in ${STAGES[p.stage]}.`),
    onError: toast.bad,
    onSettled: () => contentChanged(id),
  })
  return (
    // It scrolls sideways, so the keyboard has to reach it
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div tabIndex={0} role="group" aria-label="Projects by stage" className="flex items-start gap-3 overflow-x-auto pb-4">
      {COLUMNS.map((s) => (
        <Column key={s} stage={s} client={client} q={q} onMove={can('sources.create') ? (project, to) => move.mutate({ project, to }) : undefined} />
      ))}
    </div>
  )
}
