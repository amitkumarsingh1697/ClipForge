import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { Building2 } from 'lucide-react'
import { overviewQuery, PERIODS, successRate, type Overview } from '@/lib/analytics'
import { clientsQuery } from '@/lib/data'
import { ago, number, plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { useClientId } from '@/pages/clients/Client'
import { Filter } from '@/ui/Filter'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'
import { Results } from './Results'

const head = 'px-4 py-2.5 text-sm font-medium text-text-3'

function Tile({ name, value, note }: { name: string; value: string; note?: string }) {
  return (
    <div className="rounded-panel border border-line bg-surface-1 px-5 py-4 shadow-edge">
      <dt className="text-text-2">{name}</dt>
      <dd><span className="tabular block font-display text-3xl font-bold">{value}</span>{note && <span className="text-sm text-text-3">{note}</span>}</dd>
    </div>
  )
}

function Work({ of: o }: { of: Overview }) {
  const { slug } = useWorkspace()
  const rate = successRate(o)
  if (!o.clients) return <Panel flush><Empty icon={Building2} title="No clients yet">Add a client first. What you make and post for them is counted here.</Empty></Panel>
  return (
    <>
      <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Tile name="Clips made" value={number(o.clips_made)} />
        <Tile name="Posts published" value={number(o.published)} />
        <Tile name="Publishing success" value={rate === null ? '–' : `${rate}%`} note={rate === null ? 'Nothing was posted yet' : `${o.failed} of ${plural(o.published + o.failed, 'post')} failed`} />
        <Tile name="Posts scheduled" value={number(o.scheduled)} note="From now on" />
        <Tile name="Clients" value={number(o.clients)} />
        <Tile name="Active campaigns" value={number(o.active_campaigns)} />
        <Tile name="Waiting for approval" value={number(o.waiting)} note="Now, by you or the client" />
        <Tile name="To check by hand" value={number(o.unclear)} note="Nobody knows if they are out" />
      </dl>
      {o.platforms.length > 0 && (
        <Panel flush title="Publishing by platform">
          <table className="w-full">
            <thead><tr><th scope="col" className={`${head} px-5 text-left`}>Platform</th><th scope="col" className={`${head} text-right`}>Published</th><th scope="col" className={`${head} px-5 text-right`}>Failed</th></tr></thead>
            <tbody>
              {o.platforms.map((p) => (
                <tr key={p.platform} className="border-t border-line">
                  <th scope="row" className="px-5 py-3 text-left font-medium">{PLATFORM[p.platform]}</th>
                  <td className="tabular px-4 py-3 text-right">{number(p.published)}</td>
                  <td className="tabular px-5 py-3 text-right">{number(p.failed)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
      <Panel flush title="Clients">
        {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
        <div role="region" aria-label="Work for each client" tabIndex={0} className="overflow-x-auto focus-visible:outline-offset-[-2px]">
          <table className="w-full min-w-160">
            <thead>
              <tr>
                <th scope="col" className={`${head} px-5 text-left`}>Client</th>
                {['Clips made', 'Published', 'Failed', 'Scheduled', 'To approve'].map((c) => <th key={c} scope="col" className={`${head} text-right`}>{c}</th>)}
                <th scope="col" className={`${head} px-5 text-right`}>Last post</th>
              </tr>
            </thead>
            <tbody>
              {o.by_client.map((c) => (
                <tr key={c.id} className="border-t border-line">
                  <th scope="row" className="px-5 py-3 text-left font-medium">
                    <Link to="/w/$slug/clients/$clientId/analytics" params={{ slug, clientId: c.id }} className="underline decoration-line-strong underline-offset-3 hover:decoration-current">{c.name}</Link>
                  </th>
                  {[c.clips_made, c.published, c.failed, c.scheduled, c.waiting].map((n, i) => <td key={i} className="tabular px-4 py-3 text-right">{number(n)}</td>)}
                  <td className="px-5 py-3 text-right whitespace-nowrap text-text-2">{c.last_post_at ? ago(c.last_post_at) : 'Never'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <p className="text-sm text-text-3">Views and likes are on the page of each client. They are not added up here, because YouTube does not allow tools to combine channels of different owners.</p>
    </>
  )
}

function Agency() {
  const { id } = useWorkspace()
  const { days = 30 } = useSearch({ from: '/inside/w/$slug/analytics' })
  const navigate = useNavigate({ from: '/w/$slug/analytics' })
  return (
    <Page title="Analytics" about="The work of your agency. Choose a client to see how their posts are doing."
      actions={<Filter label="Time" value={String(days)} onChange={(v) => void navigate({ search: { days: Number(v) } })}>{PERIODS.map(([n, label]) => <option key={n} value={n}>{label}</option>)}</Filter>}>
      <div className="grid gap-6 [&>*]:min-w-0">
        <Loaded query={useQuery(overviewQuery(id, days))} rows={6}>{(o) => <Work of={o} />}</Loaded>
      </div>
    </Page>
  )
}

/** People of the client see how their own posts are doing. */
function Own() {
  const { id } = useWorkspace()
  const { client } = useSearch({ from: '/inside/w/$slug/analytics' })
  const navigate = useNavigate({ from: '/w/$slug/analytics' })
  return (
    <Page title="Analytics" about="How your posts are doing.">
      <Loaded query={useQuery(clientsQuery(id))}>
        {(all) => {
          const now = all.find((c) => c.id === client) ?? all[0]
          if (!now) return <Panel flush><Empty icon={Building2} title="Nothing to show yet">The agency has not connected you to a client yet.</Empty></Panel>
          return (
            <div className="grid gap-4 [&>*]:min-w-0">
              {all.length > 1 && <Filter label="Client" value={now.id} onChange={(v) => void navigate({ search: { client: v } })}>{all.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Filter>}
              <Results key={now.id} clientId={now.id} />
            </div>
          )
        }}
      </Loaded>
    </Page>
  )
}

export function Analytics() {
  return useWorkspace().can('sources.create', 'review.internal') ? <Agency /> : <Own />
}

export function ClientAnalytics() {
  const clientId = useClientId()
  return <Results key={clientId} clientId={clientId} />
}
