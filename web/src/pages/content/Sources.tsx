import { useMutation } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { ChevronDown, Ellipsis, Radio, RotateCcw, Square, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { contentChanged, sourceStatus, type Source } from '@/lib/content'
import { ago, duration, size } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Button, IconButton } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { Confirm } from '@/ui/Dialog'
import { cx } from '@/ui/cx'
import { Menu, MenuItem } from '@/ui/Menu'
import { Progress } from '@/ui/Progress'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'
import { ClientName } from './ClientName'
import { useJob } from './jobs'
import { Rights } from './Rights'
import { overall, Steps } from './Steps'

export function SourceRow({ source: s, showClient }: { source: Source; showClient?: boolean }) {
  const { id, slug, can } = useWorkspace()
  const [open, setOpen] = useState(false)
  const [asking, setAsking] = useState(false)
  const [rights, setRights] = useState(false)
  const { stop, retry } = useJob()
  const remove = useMutation({
    mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/sources/{source_id}', { params: { path: { org_id: id, source_id: s.id } } })),
    onSuccess: () => {
      setAsking(false)
      toast.ok('The video was deleted.')
      void contentChanged(id)
    },
  })
  const status = sourceStatus(s)
  const name = s.title || s.file_name || 'Video'
  const job = s.job
  const active = job?.status === 'queued' || job?.status === 'running'
  const over = job?.status === 'failed' || job?.status === 'cancelled'
  const now = s.progress.find((x) => x.state === 'active')
  const facts = [s.duration_s && duration(s.duration_s), s.width && s.height && `${s.width}×${s.height}`, s.bytes && size(s.bytes), `added ${ago(s.created_at)}`]
  return (
    <li className="px-5 py-3.5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 grow basis-56">
          <p className="truncate font-medium">
            {showClient ? <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId: s.project_id }} className="hover:underline">{name}</Link> : name}
          </p>
          <p className="flex flex-wrap items-center gap-x-3 text-sm text-text-3">
            {showClient && <ClientName clientId={s.client_id} />}
            <span className="tabular">{facts.filter(Boolean).join(', ')}</span>
          </p>
        </div>
        <Status tone={status.tone}>{status.text}</Status>
        <div className="flex items-center gap-1">
          {over && can('sources.create') && (
            <Button icon={RotateCcw} busy={retry.isPending} onClick={() => retry.mutate(job.id)}>
              Try again
            </Button>
          )}
          {s.live && (
            <ButtonLink icon={Radio} to="/w/$slug/projects/$projectId/live/$sourceId" params={{ slug, projectId: s.project_id, sourceId: s.id }}>
              {active ? 'Watch live' : 'Moments'}
            </ButtonLink>
          )}
          {s.rights && (
            <button type="button" aria-expanded={rights} onClick={() => setRights(!rights)} className={cx('flex h-9 items-center gap-1 rounded-control px-2.5 hover:bg-surface-2 hover:text-text max-md:h-11', s.rights.risk === 'high' ? 'text-warning' : 'text-text-2')}>
              Copyright <ChevronDown size={16} className={cx('transition-transform', rights && 'rotate-180')} aria-hidden />
            </button>
          )}
          {s.progress.length > 0 && (
            <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex h-9 items-center gap-1 rounded-control px-2.5 text-text-2 hover:bg-surface-2 hover:text-text max-md:h-11">
              Steps <ChevronDown size={16} className={cx('transition-transform', open && 'rotate-180')} aria-hidden />
            </button>
          )}
          {can('sources.create') && (
            <Menu trigger={<IconButton icon={Ellipsis} label={`Actions for ${name}`} />}>
              {active && (
                <MenuItem icon={Square} disabled={job.cancel_requested} onSelect={() => stop.mutate(job.id)}>
                  Stop
                </MenuItem>
              )}
              <MenuItem icon={Trash2} danger disabled={job?.status === 'running'} onSelect={() => setAsking(true)}>
                Delete
              </MenuItem>
            </Menu>
          )}
        </div>
      </div>
      {job?.status === 'running' && (
        <div className="mt-2.5 grid gap-1.5">
          {!s.live && <Progress label={`Progress of ${name}`} share={overall(s.progress)} />}
          {now && <p className="text-sm text-text-2">{now.label}</p>}
        </div>
      )}
      {s.error && !active && <p className="mt-2 max-w-3xl text-danger">{s.error}</p>}
      {open && (
        <div className="mt-3 rounded-control border border-line bg-canvas p-4">
          <Steps steps={s.progress} />
        </div>
      )}
      {rights && s.rights && <Rights rights={s.rights} />}
      {asking && (
        <Confirm title={`Delete ${name}?`} action="Delete" busy={remove.isPending} error={remove.error} onConfirm={() => remove.mutate()} onClose={() => setAsking(false)}>
          Its clips are deleted too. This can't be undone.
        </Confirm>
      )}
    </li>
  )
}
