import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { BellRing, CheckCheck, RotateCcw, Square } from 'lucide-react'
import { api, get, type Schemas } from '@/api/client'
import { jobsQuery, moving } from '@/lib/content'
import { ago } from '@/lib/format'
import { noticesQuery, type Notice } from '@/lib/notices'
import { queryClient } from '@/lib/query'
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
  const name = job.title || (job.kind === 'render' ? 'Clip' : 'Video')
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
          <Status tone="good">{job.kind === 'ingest' ? 'Moments found' : job.kind === 'live' ? 'Stream ended' : 'Clip ready'}</Status>
        ) : (
          <Button icon={RotateCcw} busy={retry.isPending} onClick={() => retry.mutate(job.id)}>Try again</Button>
        )}
      </div>
      {job.status === 'queued' && <Status tone="wait">Waiting</Status>}
      {job.status === 'running' && (
        <>
          {job.kind !== 'live' && <Progress label={`Progress of ${name}`} share={overall(job.progress)} />}
          <p className="text-sm text-text-2">{now?.label ?? 'Starting'}</p>
        </>
      )}
      {job.status === 'cancelled' && <Status tone="off">Stopped</Status>}
      {job.status === 'failed' && <p className="text-sm text-danger">{job.error ?? 'Failed.'}</p>}
    </li>
  )
}

function useRead() {
  const { id } = useWorkspace()
  return useMutation({
    mutationFn: (ids?: string[]) => get(api.POST('/api/v1/orgs/{org_id}/notifications/read', { params: { path: { org_id: id } }, body: { ids } })),
    onSettled: () => queryClient.invalidateQueries({ queryKey: noticesQuery(id).queryKey }),
  })
}

function News({ notice, onClose }: { notice: Notice; onClose: () => void }) {
  const { slug } = useWorkspace()
  const read = useRead()
  return (
    <li>
      <Link
        to={`/w/${slug}/${notice.path}` as never}
        onClick={() => {
          if (!notice.read_at) read.mutate([notice.id])
          onClose()
        }}
        className="group -mx-2 grid grid-cols-[0.5rem_1fr] gap-x-2.5 rounded-control px-2 py-3 hover:bg-surface-2"
      >
        <span className={notice.read_at ? '' : 'mt-2 size-2 rounded-full bg-accent-text'} />
        <span className="min-w-0">
          <span className={notice.read_at ? 'text-text-2' : 'font-medium'}>
            {!notice.read_at && <span className="sr-only">New: </span>}
            {notice.text}
          </span>
          {notice.excerpt && <span className="mt-0.5 line-clamp-2 text-sm break-words text-text-2">“{notice.excerpt}”</span>}
          <span className="block text-sm text-text-3">{ago(notice.created_at)}</span>
        </span>
      </Link>
    </li>
  )
}

export function Tray({ onClose }: { onClose: () => void }) {
  const { id, slug, can } = useWorkspace()
  const jobs = useQuery({ ...jobsQuery(id), enabled: can('sources.create') })
  const notices = useQuery({ ...noticesQuery(id), refetchOnMount: 'always' })
  const read = useRead()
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
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm">
        <Link to="/w/$slug/notifications" params={{ slug }} onClick={onClose} className="text-accent-text hover:underline">
          Choose what you are told
        </Link>
        {(notices.data?.unread ?? 0) > 0 && (
          <Button look="ghost" icon={CheckCheck} busy={read.isPending} onClick={() => read.mutate(undefined)}>Mark all as read</Button>
        )}
      </div>
      <Loaded query={{ ...notices, data: notices.data && (jobs.data ?? (can('sources.create') ? undefined : [])), error: notices.error ?? jobs.error }}>
        {(all) =>
          all.length || notices.data!.items.length ? (
            <>
              {notices.data!.items.length > 0 && (
                <section className="mb-6">
                  <h3 className="text-text-2">For you</h3>
                  <ul className="divide-y divide-line">
                    {notices.data!.items.map((n) => (
                      <News key={n.id} notice={n} onClose={onClose} />
                    ))}
                  </ul>
                </section>
              )}
              {group('In progress', all.filter((j) => moving({ job: j })))}
              {group('Did not work', all.filter((j) => j.status === 'failed'))}
              {group('Finished', all.filter((j) => j.status === 'succeeded' || j.status === 'cancelled').slice(0, 10))}
            </>
          ) : (
            <Empty icon={BellRing} title="Nothing yet">{can('sources.create') ? 'You see here what others need from you, and how far your videos are.' : 'You see here when a video waits for you.'}</Empty>
          )
        }
      </Loaded>
    </Dialog>
  )
}
