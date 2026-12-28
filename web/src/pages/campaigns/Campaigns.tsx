import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { Megaphone, Plus } from 'lucide-react'
import { useState } from 'react'
import { CAMPAIGN_STATUS, campaignsQuery, type Campaign } from '@/lib/campaigns'
import { clientsQuery } from '@/lib/data'
import { days, plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { useClientId } from '@/pages/clients/Client'
import { ClientName } from '@/pages/content/ClientName'
import { Pages } from '@/pages/content/Pages'
import { Button } from '@/ui/Button'
import { Filter } from '@/ui/Filter'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'
import { SearchBox } from '@/ui/Search'
import { Status } from '@/ui/Status'
import { CampaignForm } from './CampaignForm'

function Row({ campaign: c, showClient }: { campaign: Campaign; showClient: boolean }) {
  const { slug } = useWorkspace()
  const status = CAMPAIGN_STATUS[c.status]
  return (
    <li>
      <Link
        to="/w/$slug/campaigns/$campaignId"
        params={{ slug, campaignId: c.id }}
        className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-1 px-5 py-3.5 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px] md:grid-cols-[minmax(0,1fr)_7rem_11rem_13rem]"
      >
        <span className="min-w-0">
          <span className="block truncate font-medium">{c.name}</span>
          <span className="block truncate text-sm text-text-3">{showClient ? <ClientName clientId={c.client_id} /> : c.owner ? `Led by ${c.owner.name}` : 'Nobody leads it yet'}</span>
        </span>
        <Status tone={status.tone}>{status.text}</Status>
        <span className="tabular text-sm text-text-2">
          {plural(c.projects, 'project')}, {c.brief.target_clips ? `${c.clips_ready} of ${plural(c.brief.target_clips, 'clip')}` : plural(c.clips_ready, 'clip')}
        </span>
        <span className="text-sm text-text-3 max-md:text-right">{days(c.starts_on, c.ends_on) ?? 'No dates'}</span>
      </Link>
    </li>
  )
}

const ABOUT = 'A campaign keeps the projects for one goal together, with its dates, its platforms and what was promised.'

/** The campaigns of one client, inside its page. */
export function ClientCampaigns() {
  const { id, can } = useWorkspace()
  const clientId = useClientId()
  const campaigns = useQuery(campaignsQuery(id, { client_id: clientId, limit: 100 }))
  const [adding, setAdding] = useState(false)
  const add = can('campaigns.manage') && <Button look="primary" icon={Plus} onClick={() => setAdding(true)}>New campaign</Button>
  return (
    <>
      <Loaded query={campaigns}>
        {({ items }) =>
          items.length ? (
            <Panel flush title="Campaigns" action={add}>
              <ul className="divide-y divide-line">
                {items.map((c) => (
                  <Row key={c.id} campaign={c} showClient={false} />
                ))}
              </ul>
            </Panel>
          ) : (
            <Panel flush>
              <Empty icon={Megaphone} title="No campaigns yet" action={add}>{ABOUT}</Empty>
            </Panel>
          )
        }
      </Loaded>
      {adding && <CampaignForm clientId={clientId} onClose={() => setAdding(false)} />}
    </>
  )
}

export function Campaigns() {
  const { id, can } = useWorkspace()
  const search = useSearch({ from: '/inside/w/$slug/campaigns' })
  const navigate = useNavigate({ from: '/w/$slug/campaigns' })
  const { client, status, q, after } = search
  const campaigns = useQuery(campaignsQuery(id, { client_id: client, status, q, cursor: after }))
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [adding, setAdding] = useState(false)
  const set = (values: Partial<typeof search>) => void navigate({ search: (s) => ({ ...s, after: undefined, ...values }), replace: 'q' in values })
  const add = can('campaigns.manage') && clients.length > 0 && <Button look="primary" icon={Plus} onClick={() => setAdding(true)}>New campaign</Button>
  return (
    <Page title="Campaigns" about="What you promised each client, and how far it is." actions={add}>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox label="Find a campaign" value={q ?? ''} onFind={(text) => set({ q: text || undefined })} />
        <Filter label="Client" value={client ?? ''} onChange={(v) => set({ client: v || undefined })}>
          <option value="">All clients</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </Filter>
        <Filter label="Status" value={status ?? ''} onChange={(v) => set({ status: (v || undefined) as typeof status })}>
          <option value="">Not archived</option>
          {Object.entries(CAMPAIGN_STATUS).map(([value, { text }]) => (
            <option key={value} value={value}>{text}</option>
          ))}
        </Filter>
      </div>
      <Panel flush>
        <Loaded query={campaigns}>
          {({ items, next_cursor }) =>
            items.length ? (
              <>
                <ul className="divide-y divide-line">
                  {items.map((c) => (
                    <Row key={c.id} campaign={c} showClient />
                  ))}
                </ul>
                <Pages after={after} next={next_cursor} go={(cursor) => void navigate({ search: (s) => ({ ...s, after: cursor }) })} />
              </>
            ) : client || status || q ? (
              <Empty icon={Megaphone} title="No campaign matches" action={<Button onClick={() => set({ client: undefined, status: undefined, q: undefined })}>Clear filters</Button>} />
            ) : (
              <Empty icon={Megaphone} title="No campaigns yet" action={add}>{ABOUT}</Empty>
            )
          }
        </Loaded>
      </Panel>
      {adding && <CampaignForm clientId={client} onClose={() => setAdding(false)} />}
    </Page>
  )
}
