import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { FileChartColumn, Plus } from 'lucide-react'
import { useState } from 'react'
import { clientsQuery } from '@/lib/data'
import { ago, days } from '@/lib/format'
import { reportsQuery, type ReportItem } from '@/lib/reports'
import { useWorkspace } from '@/lib/session'
import { ClientName } from '@/pages/content/ClientName'
import { Pages } from '@/pages/content/Pages'
import { Button } from '@/ui/Button'
import { Filter } from '@/ui/Filter'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { ReportForm } from './ReportForm'
import { Schedules } from './Schedules'

export function ReportStatus({ report: r }: { report: ReportItem }) {
  if (r.status === 'collecting') return <Status tone="busy">Collecting numbers</Status>
  return r.sent_at ? <Status tone="good">{`Sent ${ago(r.sent_at)}`}</Status> : <Status tone="wait">Not sent yet</Status>
}

export function Reports() {
  const { id, slug, can } = useWorkspace()
  const { client, after } = useSearch({ from: '/inside/w/$slug/reports' })
  const navigate = useNavigate({ from: '/w/$slug/reports' })
  const reports = useQuery(reportsQuery(id, { client_id: client, cursor: after }))
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [adding, setAdding] = useState(false)
  const make = can('reports.send')
  const add = make && clients.length > 0 && <Button look="primary" icon={Plus} onClick={() => setAdding(true)}>New report</Button>
  return (
    <Page title="Reports" about={make ? 'What was posted for a client and how it did, with their logo and colour.' : 'What was posted for you, and how it did.'} actions={add}>
      {clients.length > 1 && (
        <div className="mb-4">
          <Filter label="Client" value={client ?? ''} onChange={(v) => void navigate({ search: { client: v || undefined } })}>
            <option value="">All clients</option>
            {clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </Filter>
        </div>
      )}
      {make && clients.length > 0 && <Schedules clientId={client} />}
      <Panel flush>
        <Loaded query={reports}>
          {({ items, next_cursor }) =>
            items.length ? (
              <>
                <ul className="divide-y divide-line">
                  {items.map((r) => (
                    <li key={r.id}>
                      <Link
                        to="/w/$slug/reports/$reportId"
                        params={{ slug, reportId: r.id }}
                        className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-1 px-5 py-3.5 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px] md:grid-cols-[minmax(0,1fr)_15rem_11rem]"
                      >
                        <span className="min-w-0">
                          <span className="block truncate font-medium">{r.title}</span>
                          <span className="block truncate text-sm text-text-3"><ClientName clientId={r.client_id} /></span>
                        </span>
                        <span className="text-sm text-text-2 max-md:order-3 max-md:col-span-2">{days(r.first_day, r.last_day)}</span>
                        <ReportStatus report={r} />
                      </Link>
                    </li>
                  ))}
                </ul>
                <Pages after={after} next={next_cursor} go={(cursor) => void navigate({ search: (s) => ({ ...s, after: cursor }) })} />
              </>
            ) : client ? (
              <Empty icon={FileChartColumn} title="No report for this client yet" action={add} />
            ) : (
              <Empty icon={FileChartColumn} title="No reports yet" action={add}>
                {make ? 'A report asks each platform for the numbers of the posts, and says so where there are none.' : 'Reports appear here when the agency sends them.'}
              </Empty>
            )
          }
        </Loaded>
      </Panel>
      {adding && <ReportForm clientId={client} onClose={() => setAdding(false)} />}
    </Page>
  )
}
