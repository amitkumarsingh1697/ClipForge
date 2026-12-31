import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from '@tanstack/react-router'
import { Clapperboard, Pencil, Plus } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { CAMPAIGN_STATUS, campaignQuery, PLATFORMS, type Campaign } from '@/lib/campaigns'
import { projectsQuery } from '@/lib/content'
import { days, money, number } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Results } from '@/pages/analytics/Results'
import { ProjectForm } from '@/pages/content/ProjectForm'
import { ProjectRow } from '@/pages/content/Projects'
import { ClientSwitcher } from '@/shell/ClientSwitcher'
import { Button } from '@/ui/Button'
import { Meter } from '@/ui/Meter'
import { Empty, Loaded, Page, Panel, Trail } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { CampaignForm } from './CampaignForm'
import { Earn } from './Earn'

function Brief({ campaign: c }: { campaign: Campaign }) {
  const rows: [string, ReactNode][] = [
    ['Dates', days(c.starts_on, c.ends_on)],
    ['Led by', c.owner?.name],
    ['Platforms', c.platforms.map((p) => PLATFORMS[p]).join(', ')],
    ['Goal', c.brief.goal],
    ['Who it is for', c.brief.audience],
    ['Topics', c.brief.pillars?.join(', ')],
    ['Views to reach', c.brief.target_views && number(c.brief.target_views)],
    ['Budget', c.budget_minor != null && c.currency && money(c.budget_minor, c.currency)],
    ['Notes', c.brief.notes],
  ]
  const known = rows.filter(([, value]) => value)
  return (
    <Panel title="Brief">
      <div className="grid gap-5">
        {c.brief.target_clips ? <Meter label="Finished clips" used={c.clips_ready} limit={c.brief.target_clips} unit="promised" goal /> : null}
        {known.length ? (
          <dl className="grid gap-3.5">
            {known.map(([label, value]) => (
              <div key={label}>
                <dt className="text-sm text-text-3">{label}</dt>
                <dd className="break-words whitespace-pre-line">{value}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-text-2">There is no brief yet. Edit the campaign to add its goal, dates and platforms.</p>
        )}
      </div>
    </Panel>
  )
}

function Projects({ campaign }: { campaign: Campaign }) {
  const { id, can } = useWorkspace()
  const projects = useQuery(projectsQuery(id, { campaign_id: campaign.id, sort: 'due', limit: 100 }))
  const [adding, setAdding] = useState(false)
  const add = can('sources.create') && campaign.status !== 'archived' && <Button icon={Plus} onClick={() => setAdding(true)}>New project</Button>
  return (
    <Panel flush title="Projects" action={add}>
      <Loaded query={projects}>
        {({ items }) =>
          items.length ? (
            <ul className="divide-y divide-line">
              {items.map((p) => (
                <ProjectRow key={p.id} project={p} showClient={false} />
              ))}
            </ul>
          ) : (
            <Empty icon={Clapperboard} title="No projects yet">Create one here, or edit a project of this client and choose this campaign.</Empty>
          )
        }
      </Loaded>
      {adding && <ProjectForm clientId={campaign.client_id} campaign={campaign} onClose={() => setAdding(false)} />}
    </Panel>
  )
}

export function CampaignPage() {
  const { id, slug, can } = useWorkspace()
  const { campaignId } = useParams({ from: '/inside/w/$slug/campaigns/$campaignId' })
  const campaign = useQuery(campaignQuery(id, campaignId))
  const [editing, setEditing] = useState(false)
  return (
    <Loaded query={campaign}>
      {(c) => (
        <Page
          title={c.name}
          about={<Status tone={CAMPAIGN_STATUS[c.status].tone}>{CAMPAIGN_STATUS[c.status].text}</Status>}
          actions={can('campaigns.manage') && <Button icon={Pencil} onClick={() => setEditing(true)}>Edit campaign</Button>}
          above={
            <Trail>
              <Link to="/w/$slug/campaigns" params={{ slug }}>Campaigns</Link>
              <span aria-hidden>/</span>
              <span className="ml-1"><ClientSwitcher clientId={c.client_id} /></span>
            </Trail>
          }
        >
          <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Projects campaign={c} />
            <Brief campaign={c} />
          </div>
          {c.pay && can('analytics.view') && <Earn campaign={c} pay={c.pay} />}
          {can('analytics.view') && (
            <section aria-label="Results" className="mt-8">
              <h2 className="mb-3 text-xl">Results</h2>
              {c.brief.target_views && <p className="mb-3 text-text-2">The goal is {number(c.brief.target_views)} views. Each platform counts views in its own way, so they are shown one by one.</p>}
              <Results clientId={c.client_id} campaignId={c.id} />
            </section>
          )}
          {editing && <CampaignForm campaign={c} onClose={() => setEditing(false)} />}
        </Page>
      )}
    </Loaded>
  )
}
