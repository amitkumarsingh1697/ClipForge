import { useMutation, useQuery } from '@tanstack/react-query'
import { Pause, Pencil, Play, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { clientsQuery } from '@/lib/data'
import { dateTime } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { schedulesQuery } from '@/lib/reports'
import { useWorkspace } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { ClientName } from '@/pages/content/ClientName'
import { Button, IconButton } from '@/ui/Button'
import { Confirm } from '@/ui/Dialog'
import { Loaded, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'
import { ScheduleForm } from './ScheduleForm'

type Schedule = Schemas['ScheduleOut']

export function Schedules({ clientId }: { clientId?: string }) {
  const { id, org } = useWorkspace()
  const schedules = useQuery(schedulesQuery(id, clientId))
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [form, setForm] = useState<{ schedule?: Schedule } | null>(null)
  const [removing, setRemoving] = useState<Schedule | null>(null)
  const changed = () => queryClient.invalidateQueries({ queryKey: ['org', id, 'report-schedules'] })
  const path = (s: Schedule) => ({ params: { path: { org_id: id, report_schedule_id: s.id } } })
  const pause = useMutation({
    mutationFn: (s: Schedule) => get(api.PATCH('/api/v1/orgs/{org_id}/report-schedules/{report_schedule_id}', { ...path(s), body: { active: !s.active } })),
    onError: (e) => toast.bad(e.message),
    onSettled: changed,
  })
  const remove = useMutation({
    mutationFn: (s: Schedule) => get(api.DELETE('/api/v1/orgs/{org_id}/report-schedules/{report_schedule_id}', path(s))),
    onSuccess: () => setRemoving(null),
    onSettled: changed,
  })
  return (
    <Panel flush title="Regular reports" className="mb-6" action={<Button icon={Plus} onClick={() => setForm({})}>Add</Button>}>
      <Loaded query={schedules} rows={1}>
        {(items) =>
          items.length ? (
            <ul aria-label="Regular reports" className="divide-y divide-line">
              {items.map((s) => (
                <li key={s.id} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-5 py-3">
                  <div className="min-w-0">
                    <p className="truncate font-medium">{s.title}</p>
                    <p className="text-sm text-text-3">
                      <ClientName clientId={s.client_id} />, {s.every === 'week' ? 'every Monday' : 'on the 1st of each month'}{s.platform && `, ${PLATFORM[s.platform]} only`}.{' '}
                      {s.send ? `Goes to ${s.recipients.map((p) => p.name).join(', ')}.` : 'Waits for you to send it.'}
                    </p>
                  </div>
                  <div className="flex items-center gap-1">
                    {s.active ? (
                      <span className="mr-2 text-sm text-text-2">Next: {dateTime(s.next_at, clients.find((c) => c.id === s.client_id)?.timezone ?? org.timezone)}</span>
                    ) : (
                      <Status tone="off" className="mr-2">Paused</Status>
                    )}
                    <IconButton icon={s.active ? Pause : Play} label={`${s.active ? 'Pause' : 'Go on with'} ${s.title}`} disabled={pause.isPending} onClick={() => pause.mutate(s)} />
                    <IconButton icon={Pencil} label={`Change ${s.title}`} onClick={() => setForm({ schedule: s })} />
                    <IconButton icon={Trash2} label={`Delete ${s.title}`} onClick={() => setRemoving(s)} />
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-5 py-4 text-text-2">None yet. A regular report is made every week or month, and can go to the client by itself.</p>
          )
        }
      </Loaded>
      {form && <ScheduleForm schedule={form.schedule} clientId={clientId} onClose={() => setForm(null)} />}
      {removing && (
        <Confirm title={`Delete “${removing.title}”?`} action="Delete" busy={remove.isPending} error={remove.error} onClose={() => setRemoving(null)} onConfirm={() => remove.mutate(removing)}>
          No more of these reports are made. The ones that exist stay.
        </Confirm>
      )}
    </Panel>
  )
}
