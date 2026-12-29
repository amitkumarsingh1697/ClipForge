import { keepPreviousData, useMutation, useQuery, type UseQueryResult } from '@tanstack/react-query'
import { useNavigate, useSearch } from '@tanstack/react-router'
import { useCallback, useState, type ReactNode } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { ago, date, dateTime, money, number, size } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { FormError } from '@/ui/Field'
import { Loaded, Panel } from '@/ui/Page'
import { SearchBox } from '@/ui/Search'
import { Status } from '@/ui/Status'
import { JOB_KIND } from './data'

const cell = 'px-4 py-3 text-left align-top first:pl-5 last:pr-5'

/** One page of rows, with the way to the next one. */
function Table<T extends { id: string | number }>({ title, action, query, page, turn, heads, empty, row }: {
  title: string
  action?: ReactNode
  query: UseQueryResult<{ items: T[]; more: boolean }>
  page: number
  turn: (page: number) => void
  heads: string[]
  empty: string
  row: (item: T) => ReactNode[]
}) {
  return (
    <Panel title={title} action={action} flush>
      <Loaded query={query}>
        {({ items, more }) => (
          <>
            {items.length ? (
              // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- what scrolls has to be reachable with the keyboard
              <div role="region" aria-label={title} tabIndex={0} className="overflow-x-auto focus-visible:outline-offset-[-2px]">
                <table className="w-full min-w-200">
                  <thead><tr>{heads.map((h) => <th key={h} scope="col" className="px-4 py-2.5 text-left text-sm font-medium whitespace-nowrap text-text-2 first:pl-5 last:pr-5">{h}</th>)}</tr></thead>
                  <tbody>
                    {items.map((i) => {
                      const [first, ...rest] = row(i)
                      return (
                        <tr key={i.id} className="border-t border-line">
                          <th scope="row" className={`${cell} font-normal`}>{first}</th>
                          {rest.map((c, n) => <td key={n} className={cell}>{c}</td>)}
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            ) : <p className="p-5 text-text-2">{empty}</p>}
            {(page > 0 || more) && (
              <div className="flex justify-end gap-2 border-t border-line px-5 py-3">
                <Button disabled={!page} onClick={() => turn(page - 1)}>Newer</Button>
                <Button disabled={!more} onClick={() => turn(page + 1)}>Older</Button>
              </div>
            )}
          </>
        )}
      </Loaded>
    </Panel>
  )
}

const Two = ({ top, below }: { top: ReactNode; below?: ReactNode }) => (
  <>
    <span className="block font-medium break-words">{top}</span>
    {below && <span className="block text-sm break-all text-text-3">{below}</span>}
  </>
)

function useFound(to: '/admin/people' | '/admin/workspaces') {
  const { q = '' } = useSearch({ strict: false }) as { q?: string }
  const [page, turn] = useState(0)
  const navigate = useNavigate()
  const find = useCallback((text: string) => {
    turn(0)
    void navigate({ to, search: { q: text || undefined }, replace: true })
  }, [navigate, to])
  return { q, page, turn, find }
}

export function Workspaces() {
  const { q, page, turn, find } = useFound('/admin/workspaces')
  const query = useQuery({
    queryKey: ['admin', 'workspaces', q, page],
    queryFn: () => get(api.GET('/api/v1/admin/workspaces', { params: { query: { q, page } } })),
    placeholderData: keepPreviousData,
  })
  return (
    <Table
      title="Workspaces"
      action={<SearchBox label="Name, or an owner's whole email" value={q} onFind={find} />}
      query={query} page={page} turn={turn}
      heads={['Workspace', 'Plan', 'People', 'Clients', 'Minutes this month', 'Storage', 'Paid so far', 'Failed jobs, 7 days']}
      empty="No workspace was found."
      row={(w) => [
        <Two key="n" top={w.name} below={`${w.owners.join(', ') || 'No owner'}, since ${date(w.created_at)}`} />,
        w.deleted_at ? <Status key="d" tone="off">{`Deleted ${ago(w.deleted_at)}`}</Status> : w.plan,
        number(w.people), number(w.clients), number(Math.round(w.minutes)), size(w.storage_bytes), money(w.paid, 'INR'),
        w.failed_jobs ? <Status key="f" tone="warn">{number(w.failed_jobs)}</Status> : '0',
      ]}
    />
  )
}

type Person = Schemas['AdminPerson']

export function People() {
  const { q, page, turn, find } = useFound('/admin/people')
  const [asked, setAsked] = useState<Person | null>(null)
  const query = useQuery({
    queryKey: ['admin', 'people', q, page],
    queryFn: () => get(api.GET('/api/v1/admin/people', { params: { query: { q, page } } })),
    placeholderData: keepPreviousData,
  })
  const block = useMutation({
    mutationFn: (p: Person) => get(api.PUT('/api/v1/admin/people/{person_id}/blocked', { params: { path: { person_id: p.id } }, body: { blocked: !p.blocked_at } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin'] })
      setAsked(null)
    },
  })
  return (
    <>
      <Table
        title="People"
        action={<SearchBox label="Name or email" value={q} onFind={find} />}
        query={query} page={page} turn={turn}
        heads={['Person', 'Workspaces', 'Account since', 'Last here', 'State', '']}
        empty="Nobody was found."
        row={(p) => [
          <Two key="n" top={p.name} below={p.email} />,
          p.workspaces.join(', ') || 'None',
          date(p.created_at),
          p.seen_at ? ago(p.seen_at) : 'Never',
          p.blocked_at ? <Status key="s" tone="bad">{`Blocked ${ago(p.blocked_at)}`}</Status> : p.confirmed ? <Status key="s" tone="good">{p.is_admin ? 'Administrator' : 'Active'}</Status> : <Status key="s" tone="wait">Email not confirmed</Status>,
          !p.is_admin && <Button key="b" aria-label={`${p.blocked_at ? 'Unblock' : 'Block'} ${p.email}`} onClick={() => setAsked(p)}>{p.blocked_at ? 'Unblock' : 'Block'}</Button>,
        ]}
      />
      {asked && (
        <Dialog title={`${asked.blocked_at ? 'Unblock' : 'Block'} ${asked.name}?`} onClose={() => setAsked(null)}>
          <div className="grid gap-5">
            <p>
              {asked.blocked_at
                ? `${asked.email} can sign in again.`
                : `${asked.email} is signed out everywhere and can't sign in. Their workspaces go on, also planned posts. Nothing is deleted.`}
            </p>
            <FormError error={block.error} />
            <Button look={asked.blocked_at ? 'primary' : 'danger'} busy={block.isPending} onClick={() => block.mutate(asked)}>{asked.blocked_at ? 'Unblock' : 'Block'}</Button>
          </div>
        </Dialog>
      )}
    </>
  )
}

function subscriptionState(s: Schemas['AdminSubscription']): ReactNode {
  if (s.refund) return <Status tone="bad">Paid after its end: pay it back</Status>
  if (s.past_due_since) return <Status tone="bad">{`Payment failed ${ago(s.past_due_since)}`}</Status>
  if (s.cancelled_at) return <Status tone="off">{`Ended ${ago(s.cancelled_at)}`}</Status>
  if (s.cancel) return <Status tone="wait">Ends after the paid time</Status>
  if (s.status === 'created') return <Status tone="wait">Not paid yet</Status>
  return <Status tone="good">{s.status === 'authenticated' ? 'Starts later' : 'Running'}</Status>
}

export function Payments() {
  const [page, turn] = useState(0)
  const query = useQuery({
    queryKey: ['admin', 'payments', page],
    queryFn: () => get(api.GET('/api/v1/admin/payments', { params: { query: { page } } })),
    placeholderData: keepPreviousData,
  })
  return (
    <div className="grid gap-6">
      <Table
        title="Subscriptions" query={query} page={page} turn={turn}
        heads={['Workspace', 'Plan', 'A month, with tax', 'State', 'Paid until', 'At the payment provider']}
        empty="Nobody has subscribed yet."
        row={(s) => [
          <Two key="w" top={s.workspace} below={`since ${date(s.created_at)}`} />, s.plan, money(s.total, 'INR'), subscriptionState(s),
          s.current_end ? date(s.current_end) : 'Not yet', <span key="x" className="text-sm break-all text-text-2">{s.external_id}</span>,
        ]}
      />
      {query.data && (
        <Panel title="Newest messages from the payment provider" flush>
          {query.data.events.length ? (
            <ul aria-label="Messages from the payment provider" className="divide-y divide-line">
              {query.data.events.map((e) => (
                <li key={`${e.provider}-${e.id}`} className="flex flex-wrap items-baseline justify-between gap-x-4 px-5 py-2.5">
                  <span>{e.kind}<span className="text-text-3"> {e.workspace ?? 'unknown workspace'}, {e.external_id}</span></span>
                  <span className="text-sm text-text-2">{dateTime(e.received_at)}</span>
                </li>
              ))}
            </ul>
          ) : <p className="p-5 text-text-2">No message has arrived yet.</p>}
        </Panel>
      )}
    </div>
  )
}

export function Jobs() {
  const [page, turn] = useState(0)
  const query = useQuery({
    queryKey: ['admin', 'jobs', page],
    queryFn: () => get(api.GET('/api/v1/admin/jobs', { params: { query: { page } } })),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  })
  return (
    <Table
      title="Running, waiting, and failed in 30 days" query={query} page={page} turn={turn}
      heads={['Job', 'Workspace', 'State', 'Reason', 'Tries', 'Worker', 'Asked for']}
      empty="No job is waiting, and none has failed."
      row={(j) => [
        JOB_KIND[j.kind] ?? j.kind, j.workspace,
        j.status === 'failed' ? <Status key="s" tone="bad">Failed</Status> : j.status === 'running' ? <Status key="s" tone="busy">Running</Status> : <Status key="s" tone="wait">Waiting</Status>,
        j.error_code ?? '', number(j.attempt), <span key="w" className="text-sm break-all text-text-2">{j.worker}</span>, dateTime(j.created_at),
      ]}
    />
  )
}

const DONE: Record<string, string> = {
  opened: 'opened this area', searched_people: 'searched people for', blocked: 'blocked', unblocked: 'unblocked',
  switched_on: 'turned on', switched_off: 'turned off', made_admin: 'made an administrator of', removed_admin: 'took the administrator rights of',
}

export function Log() {
  const [page, turn] = useState(0)
  const query = useQuery({
    queryKey: ['admin', 'log', page],
    queryFn: () => get(api.GET('/api/v1/admin/log', { params: { query: { page } } })),
    placeholderData: keepPreviousData,
  })
  return (
    <Table
      title="What administrators did" query={query} page={page} turn={turn} heads={['Who', 'What', 'When']} empty="Nothing yet."
      row={(l) => [l.admin, `${DONE[l.action] ?? l.action} ${l.subject}`, dateTime(l.occurred_at)]}
    />
  )
}
