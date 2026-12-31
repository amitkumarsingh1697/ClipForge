import { useMutation, useQuery } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { ago, money, number, plural, size } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { FormError } from '@/ui/Field'
import { Loaded, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { JOB_KIND, overviewQuery } from './data'

type Switch = Schemas['SwitchOut']
const SWITCHES: Record<Switch['id'], [string, string, string]> = {
  registration: ['New accounts', 'Anybody can make an account.', 'Nobody can make an account until you turn this on again. People who have one keep working.'],
  processing: ['Video work', 'Workers take new videos and clips.', 'New videos and clips wait until you turn this on again. What a worker has started is finished.'],
  publishing: ['Posting', 'Planned posts go out by themselves.', 'Planned posts of all agencies wait until you turn this on again, and then go out late.'],
}
const PLATFORMS: Record<string, string> = { youtube: 'YouTube', instagram: 'Instagram', facebook: 'Facebook', tiktok: 'TikTok' }

function Figure({ label, value, more }: { label: string; value: string; more: string }) {
  return (
    <div className="rounded-panel border border-line bg-surface-1 px-5 py-4 shadow-edge">
      <dt className="text-text-2">{label}</dt>
      <dd className="tabular mt-1 font-display text-2xl font-semibold">{value}</dd>
      <dd className="text-sm text-text-3">{more}</dd>
    </div>
  )
}

function Rows({ empty, children }: { empty: string; children: ReactNode[] }) {
  return children.length ? <ul className="divide-y divide-line">{children}</ul> : <p className="p-5 text-text-2">{empty}</p>
}

function Line({ name, about, children }: { name: string; about?: string; children: ReactNode }) {
  return (
    <li className="flex min-h-12 items-center justify-between gap-4 px-5 py-2.5">
      <span className="min-w-0">
        <span className="block truncate">{name}</span>
        {about && <span className="block text-sm text-text-3">{about}</span>}
      </span>
      {children}
    </li>
  )
}

/** Mostly failing is bad news, some failing is normal. */
const Worked = ({ ok, failed, words = ['worked', 'failed'] }: { ok: number; failed: number; words?: [string, string] }) => (
  <Status tone={!failed ? 'good' : failed > ok ? 'bad' : 'warn'}>{failed ? `${number(ok)} ${words[0]}, ${number(failed)} ${words[1]}` : `${number(ok)} ${words[0]}`}</Status>
)

function Switches({ all }: { all: Switch[] }) {
  const [asked, setAsked] = useState<Switch | null>(null)
  const turn = useMutation({
    mutationFn: (s: Switch) => get(api.PUT('/api/v1/admin/switches/{switch_id}', { params: { path: { switch_id: s.id } }, body: { is_on: !s.is_on } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin'] })
      setAsked(null)
    },
  })
  return (
    <Panel title="Switches" flush>
      <Rows empty="">
        {all.map((s) => (
          <Line key={s.id} name={SWITCHES[s.id][0]} about={s.is_on ? SWITCHES[s.id][1] : `Off since ${ago(s.changed_at!)}`}>
            <span className="flex items-center gap-4">
              <Status tone={s.is_on ? 'good' : 'bad'}>{s.is_on ? 'On' : 'Off'}</Status>
              <Button aria-label={`${s.is_on ? 'Turn off' : 'Turn on'}: ${SWITCHES[s.id][0]}`} onClick={() => setAsked(s)}>{s.is_on ? 'Turn off' : 'Turn on'}</Button>
            </span>
          </Line>
        ))}
      </Rows>
      {asked && (
        <Dialog title={`${asked.is_on ? 'Turn off' : 'Turn on'}: ${SWITCHES[asked.id][0]}`} onClose={() => setAsked(null)}>
          <div className="grid gap-5">
            <p>{asked.is_on ? SWITCHES[asked.id][2] : `${SWITCHES[asked.id][1]} What waited starts now.`}</p>
            <FormError error={turn.error} />
            <Button look={asked.is_on ? 'danger' : 'primary'} busy={turn.isPending} onClick={() => turn.mutate(asked)}>{asked.is_on ? 'Turn off' : 'Turn on'}</Button>
          </div>
        </Dialog>
      )}
    </Panel>
  )
}

export function Overview() {
  return (
    <Loaded query={useQuery(overviewQuery)}>
      {(o) => {
        const missing = (['worker', 'courier'] as const).filter((k) => !o.processes.some((p) => p.kind === k && p.alive))
        return (
          <div className="grid gap-6">
            <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Figure label="Workspaces" value={number(o.workspaces)} more={`${number(o.new_workspaces)} new in 7 days`} />
              <Figure label="People" value={number(o.people)} more={`${number(o.active_people)} here in the last 7 days`} />
              <Figure label="Paid every month" value={money(o.monthly, 'INR')} more="With tax, running subscriptions" />
              <Figure label="Storage" value={size(o.storage_bytes)} more={`${plural(Math.round(o.processed_minutes), 'minute')} of video in 30 days`} />
            </dl>
            <div className="grid items-start gap-6 lg:grid-cols-2">
              <Panel title="What runs" flush>
                <Rows empty="">
                  {[
                    ...o.processes.map((p) => (
                      <Line key={p.name} name={{ worker: 'Worker', courier: 'Courier', live: 'Worker for live streams' }[p.kind]} about={`${p.name}, started ${ago(p.started_at)}`}>
                        <Status tone={p.alive ? 'good' : 'bad'}>{p.alive ? 'Running' : `Silent since ${ago(p.seen_at)}`}</Status>
                      </Line>
                    )),
                    ...missing.map((k) => (
                      <Line key={k} name={k === 'worker' ? 'No worker runs' : 'No courier runs'} about={k === 'worker' ? 'Videos and clips wait.' : 'No emails, posts or payments.'}>
                        <Status tone="bad">Start one</Status>
                      </Line>
                    )),
                    <Line key="queue" name="Waiting jobs" about={o.queue.oldest ? `The oldest has waited since ${ago(o.queue.oldest)}` : undefined}>
                      <span className="tabular whitespace-nowrap">{number(o.queue.waiting)}, {number(o.queue.running)} running</span>
                    </Line>,
                    <Line key="late" name="Posts that are late" about="By more than 10 minutes">
                      <Status tone={o.late_posts ? 'bad' : 'good'}>{o.late_posts ? number(o.late_posts) : 'None'}</Status>
                    </Line>,
                    <Line key="db" name="Database" about={`PostgreSQL ${o.database}`}><span className="tabular">{size(o.database_bytes)}</span></Line>,
                  ]}
                </Rows>
              </Panel>
              <Switches all={o.switches} />
              <Panel title="Jobs in 24 hours" flush>
                <Rows empty="No job has ended in the last 24 hours.">
                  {o.jobs.map((j) => <Line key={j.kind} name={JOB_KIND[j.kind] ?? j.kind}><Worked {...j} /></Line>)}
                </Rows>
              </Panel>
              <Panel title="AI in 24 hours" flush>
                <Rows empty="No AI was asked in the last 24 hours.">
                  {o.ai.map((a) => <Line key={a.name} name={a.name} about={`${number((a.ms ?? 0) / 1000)} seconds on average`}><Worked {...a} /></Line>)}
                </Rows>
              </Panel>
              <Panel title="Posts in 7 days" flush>
                <Rows empty="Nothing was posted in the last 7 days.">
                  {o.posts.map((p) => <Line key={p.name} name={PLATFORMS[p.name] ?? p.name}><Worked {...p} words={['posted', 'failed']} /></Line>)}
                </Rows>
              </Panel>
              <Panel title="Connected accounts" flush>
                <Rows empty="No account is connected.">
                  {o.accounts.map((a) => <Line key={a.name} name={PLATFORMS[a.name] ?? a.name}><Worked {...a} words={['connected', 'to connect again']} /></Line>)}
                </Rows>
              </Panel>
              <Panel title="Plans" flush>
                <Rows empty="No workspace yet.">
                  {o.plans.map((p) => <Line key={p.name} name={p.name}><span className="tabular">{plural(p.workspaces, 'workspace')}</span></Line>)}
                </Rows>
              </Panel>
            </div>
          </div>
        )
      }}
    </Loaded>
  )
}
