import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { BellRing, RotateCcw, Square } from 'lucide-react'
import type { Schemas } from '@/api/client'
import { jobsQuery, moving } from '@/lib/content'
import { ago } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { ClientName } from '@/pages/content/ClientName'
import { useJob } from '@/pages/content/jobs'
import { overall } from '@/pages/content/Steps'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Empty, Loaded } from '@/ui/Page'
import { Progress } from '@/ui/Progress'
import { Status } from '@/ui/Status'

type Job = Schemas['JobOut']

function Row({ job, onClose }: { job: Job; onClose: () => void }) {
  const { slug } = useWorkspace()
  const { stop, retry } = useJob()
  const name = job.title || (job.kind === 'ingest' ? 'Video' : 'Clip')
  const active = moving({ job })
  const now = job.progress.find((s) => s.state === 'active')
  return (
    <li className="grid gap-2 py-3.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          {job.project_id ? (
            <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId: job.project_id }} search={job.kind === 'render' ? { clip: job.subject_id } : {}} onClick={onClose} className="block truncate font-medium hover:underline">
              {name}
            </Link>
          ) : (
            <p className="truncate font-medium">{name}</p>
          )}
          <p className="flex items-center gap-2 text-sm text-text-3">
            <ClientName clientId={job.client_id} /> <span className="shrink-0">{ago(job.finished_at ?? job.created_at)}</span>
          </p>
        </div>
        {active ? (
          <Button look="ghost" icon={Square} busy={stop.isPending || job.cancel_requested} onClick={() => stop.mutate(job.id)}>Stop</Button>
        ) : job.status === 'succeeded' ? (
          <Status tone="good">{job.kind === 'ingest' ? 'Moments found' : 'Clip ready'}</Status>
        ) : (
          <Button icon={RotateCcw} busy={retry.isPending} onClick={() => retry.mutate(job.id)}>Try again</Button>
        )}
      </div>
      {job.status === 'queued' && <Status tone="wait">Waiting</Status>}
      {job.status === 'running' && (
        <>
          <Progress label={`Progress of ${name}`} share={overall(job.progress)} />
          <p className="text-sm text-text-2">{now?.label ?? 'Starting'}</p>
        </>
      )}
      {job.status === 'cancelled' && <Status tone="off">Stopped</Status>}
      {job.status === 'failed' && <p className="text-sm text-danger">{job.error ?? 'Failed.'}</p>}
    </li>
  )
}

export function Tray({ onClose }: { onClose: () => void }) {
  const { id } = useWorkspace()
  const jobs = useQuery(jobsQuery(id))
  const group = (title: string, items: Job[]) =>
    items.length > 0 && (
      <section key={title} className="mb-6">
        <h3 className="text-text-2">{title}</h3>
        <ul className="divide-y divide-line">
          {items.map((j) => (
            <Row key={j.id} job={j} onClose={onClose} />
          ))}
        </ul>
      </section>
    )
  return (
    <Dialog side title="Notifications" onClose={onClose}>
      <Loaded query={jobs}>
        {(all) =>
          all.length ? (
            <>
              {group('In progress', all.filter((j) => moving({ job: j })))}
              {group('Did not work', all.filter((j) => j.status === 'failed'))}
              {group('Finished', all.filter((j) => j.status === 'succeeded' || j.status === 'cancelled').slice(0, 20))}
            </>
          ) : (
            <Empty icon={BellRing} title="Nothing yet">When videos are processed, you see here how far they are, what is ready and what went wrong.</Empty>
          )
        }
      </Loaded>
    </Dialog>
  )
}
