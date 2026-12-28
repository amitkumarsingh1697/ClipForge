import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { Clapperboard, Film, ListChecks } from 'lucide-react'
import type { Schemas } from '@/api/client'
import { clipStatus, STAGES, workQuery } from '@/lib/content'
import { date, isPast } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { ClientName } from '@/pages/content/ClientName'
import { titleOf } from '@/pages/content/Clips'
import { ClipView } from '@/pages/content/ClipView'
import { cx } from '@/ui/cx'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'

function Row({ task }: { task: Schemas['Task'] }) {
  const { slug, org } = useWorkspace()
  const { project: p, clip: c, due_at } = task
  const late = !!due_at && isPast(due_at)
  const Icon = p ? Clapperboard : Film
  const look = 'grid grid-cols-[1.25rem_minmax(0,1fr)_auto] items-center gap-x-4 px-5 py-3.5 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px] md:grid-cols-[1.25rem_minmax(0,1fr)_11rem_10rem]'
  const inside = (
    <>
      <Icon size={18} className="text-text-3" aria-label={p ? 'Project' : 'Clip'} />
      <span className="min-w-0">
        <span className="block truncate font-medium">{p ? p.name : titleOf(c!)}</span>
        <span className="flex text-sm text-text-3"><ClientName clientId={(p ?? c)!.client_id} /></span>
      </span>
      <span className="max-md:hidden">{p ? <span className="text-text-2">{STAGES[p.stage]}</span> : <Status tone={clipStatus(c!).tone}>{clipStatus(c!).text}</Status>}</span>
      <span className={cx('text-right text-sm', late ? 'text-danger' : 'text-text-3')}>{due_at ? `${late ? 'Was due' : 'Due'} ${date(due_at, org.timezone)}` : 'No due date'}</span>
    </>
  )
  return (
    <li>
      {p ? (
        <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId: p.id }} className={look}>{inside}</Link>
      ) : (
        <Link to="/w/$slug/work" params={{ slug }} search={{ clip: c!.id }} resetScroll={false} className={look}>{inside}</Link>
      )}
    </li>
  )
}

export function MyWork() {
  const { id } = useWorkspace()
  const work = useQuery(workQuery(id))
  const { clip } = useSearch({ from: '/inside/w/$slug/work' })
  const navigate = useNavigate({ from: '/w/$slug/work' })
  return (
    <Page title="My work" about="Projects you lead and clips given to you, the most urgent first.">
      <Panel flush>
        <Loaded query={work}>
          {(items) =>
            items.length ? (
              <ul className="divide-y divide-line">
                {items.map((t) => (
                  <Row key={(t.project ?? t.clip)!.id} task={t} />
                ))}
              </ul>
            ) : (
              <Empty icon={ListChecks} title="Nothing is assigned to you">Someone can make you the lead of a project, or give you a clip. Both appear here with their due date.</Empty>
            )
          }
        </Loaded>
      </Panel>
      {clip && <ClipView key={clip} clipId={clip} onClose={() => void navigate({ search: {}, resetScroll: false })} />}
    </Page>
  )
}
