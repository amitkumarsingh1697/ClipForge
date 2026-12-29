import { useQuery } from '@tanstack/react-query'
import { Link, Navigate, useNavigate, useSearch, type LinkProps } from '@tanstack/react-router'
import { ArrowRight, CircleAlert, CircleCheck, CircleCheckBig, Lightbulb, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { api, get } from '@/api/client'
import { difference, kind, newestInsightsQuery, overviewQuery, successRate } from '@/lib/analytics'
import { dashboardQuery, MANUAL_STAGES, STAGES, type Project } from '@/lib/content'
import { clientsQuery, usageQuery } from '@/lib/data'
import { date, isPast, number, plural } from '@/lib/format'
import { useMe, useWorkspace } from '@/lib/session'
import { PLATFORM } from '@/lib/social'
import { ClientName } from '@/pages/content/ClientName'
import { ClipCard, ClipGrid } from '@/pages/content/Clips'
import { ClipView } from '@/pages/content/ClipView'
import { Event } from '@/pages/settings/Activity'
import { USAGE_WORDS } from '@/pages/settings/Usage'
import { ButtonLink } from '@/ui/ButtonLink'
import { cx } from '@/ui/cx'
import { Meter } from '@/ui/Meter'
import { Loaded, Page, Panel } from '@/ui/Page'
import { ClipsByDay } from './ClipsByDay'
import { Setup } from './Setup'

type To = Pick<LinkProps, 'to' | 'search'>

/** A number, and the list it counts one click away. */
function Tile({ label, value, note, ...to }: { label: string; value: number; note?: string } & To) {
  const { slug } = useWorkspace()
  return (
    <Link {...to} params={{ slug } as never} className="lift group rounded-panel border border-line bg-surface-1 px-5 py-4 shadow-edge hover:border-line-strong">
      <span className="flex items-center justify-between gap-2 text-text-2">
        {label}
        <ArrowRight size={16} className="text-text-3 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden />
      </span>
      <span className="mt-1 block font-display text-3xl font-bold">{number(value)}</span>
      {note && <span className="block text-sm text-text-3">{note}</span>}
    </Link>
  )
}

const More = ({ children, ...to }: To & { children: ReactNode }) => {
  const { slug } = useWorkspace()
  return <ButtonLink look="ghost" {...to} params={{ slug } as never} className="-mr-3">{children}</ButtonLink>
}

function Task({ icon: Icon, children, ...to }: LinkProps & { icon: LucideIcon; children: ReactNode }) {
  return (
    <li>
      <Link {...to} className="group flex items-center gap-3 px-5 py-3 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px]">
        <Icon size={18} className="shrink-0 text-warning" aria-hidden />
        <span className="min-w-0 grow">{children}</span>
        <ArrowRight size={16} className="shrink-0 text-text-3" aria-hidden />
      </Link>
    </li>
  )
}

/** Only what someone has to do something about. */
function NeedsYou({ toReview, videos, clips, late }: { toReview: number; videos: number; clips: number; late: Project[] }) {
  const { id, slug, can } = useWorkspace()
  const all = useQuery(clientsQuery(id)).data ?? []
  const unsure = can('clients.manage') ? all.filter((c) => !c.rights_attested_at) : []
  const nothing = !toReview && !videos && !clips && !unsure.length && !late.length
  return (
    <Panel flush title="Needs you">
      {nothing ? (
        <p className="flex items-center gap-2.5 px-5 py-6 text-text-2">
          <CircleCheck size={18} className="text-success" aria-hidden /> Nothing is waiting for you.
        </p>
      ) : (
        <ul className="divide-y divide-line">
          {toReview > 0 && <Task icon={CircleCheckBig} to="/w/$slug/approvals" params={{ slug }}>{plural(toReview, 'clip')} waiting for your review</Task>}
          {videos > 0 && <Task icon={CircleAlert} to="/w/$slug/library" params={{ slug }} search={{ show: 'videos', status: 'failed' }}>{plural(videos, 'video')} could not be processed</Task>}
          {clips > 0 && <Task icon={CircleAlert} to="/w/$slug/library" params={{ slug }} search={{ status: 'failed' }}>{plural(clips, 'clip')} could not be made</Task>}
          {late.map((p) => (
            <Task key={p.id} icon={CircleAlert} to="/w/$slug/projects/$projectId" params={{ slug, projectId: p.id }}>{p.name} is past its due date</Task>
          ))}
          {unsure.slice(0, 5).map((c) => (
            <Task key={c.id} icon={CircleAlert} to="/w/$slug/clients/$clientId" params={{ slug, clientId: c.id }}>Confirm that {c.name} allows you to use their videos</Task>
          ))}
        </ul>
      )}
    </Panel>
  )
}

/** Where the projects stand. Stages that are reached through reviews and publishing appear once a project is there. */
function Pipeline({ stages }: { stages: { stage: Project['stage']; projects: number }[] }) {
  const { slug } = useWorkspace()
  const shown = stages.filter((s) => s.stage !== 'archived' && (s.projects > 0 || (MANUAL_STAGES as readonly string[]).includes(s.stage)))
  const most = Math.max(1, ...shown.map((s) => s.projects))
  return (
    <Panel flush title="Projects by stage" action={<More to="/w/$slug/projects">All projects</More>}>
      <ul className="grid py-2">
        {shown.map((s) => (
          <li key={s.stage}>
            <Link to="/w/$slug/projects" params={{ slug }} search={{ stage: s.stage }} className="group grid grid-cols-[8.5rem_minmax(0,1fr)] items-center gap-3 px-5 py-2 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px]">
              <span className="truncate text-text-2">{STAGES[s.stage]}</span>
              <span className="flex items-center gap-2.5">
                {s.projects > 0 && <span className="h-4 rounded-r-[4px] bg-chart group-hover:brightness-115" style={{ width: `calc(${(s.projects / most) * 100}% - 2.5rem)`, minWidth: 4 }} />}
                <span className="tabular font-medium">{number(s.projects)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function Due({ projects }: { projects: Project[] }) {
  const { slug, org } = useWorkspace()
  return (
    <Panel flush title="Due next">
      {projects.length ? (
        <ul className="divide-y divide-line">
          {projects.map((p) => (
            <li key={p.id}>
              <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId: p.id }} className="flex items-center justify-between gap-4 px-5 py-2.5 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px]">
                <span className="min-w-0">
                  <span className="block truncate font-medium">{p.name}</span>
                  <span className="flex text-sm text-text-3"><ClientName clientId={p.client_id} /></span>
                </span>
                <span className={cx('shrink-0 text-sm', isPast(p.due_at!) ? 'text-danger' : 'text-text-2')}>{isPast(p.due_at!) && 'Was due '}{date(p.due_at!, org.timezone)}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-5 py-6 text-text-2">No unfinished project has a due date.</p>
      )}
    </Panel>
  )
}

/** What went out, and what is about to. */
function Publishing() {
  const { id, slug } = useWorkspace()
  const o = useQuery(overviewQuery(id, 30)).data
  if (!o || !(o.published + o.failed + o.scheduled + o.active_campaigns)) return null
  const rate = successRate(o)
  const rows = [
    ['Posts published', number(o.published)], ['Publishing success', rate === null ? '–' : `${rate}%`], ['Posts scheduled', number(o.scheduled)],
    ['Active campaigns', number(o.active_campaigns)],
  ]
  return (
    <Panel title="Publishing, last 30 days" action={<ButtonLink look="ghost" to="/w/$slug/analytics" params={{ slug }} className="-mr-3">Analytics</ButtonLink>}>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
        {rows.map(([name, value]) => (
          <div key={name}><dt className="text-text-2">{name}</dt><dd className="tabular font-display text-2xl font-bold">{value}</dd></div>
        ))}
      </dl>
    </Panel>
  )
}

/** One thing that works for each client, when there is enough to go by. */
function Works() {
  const { id, slug } = useWorkspace()
  const found = useQuery(newestInsightsQuery(id)).data
  if (!found?.length) return null
  return (
    <Panel flush title="What works for your clients">
      <ul className="divide-y divide-line">
        {found.map(({ client_id, client, platform, finding: f }) => (
          <li key={client_id}>
            <Link to="/w/$slug/clients/$clientId/analytics" params={{ slug, clientId: client_id }} className="flex items-center gap-3 px-5 py-3 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px]">
              <Lightbulb size={18} className="shrink-0 text-accent-text" aria-hidden />
              <span className="min-w-0 grow">
                <span className="block"><span className="font-medium">{client}</span>: make {f.more ? 'more' : 'fewer'} {kind(f)}</span>
                <span className="block text-sm text-text-3">{difference(f.ratio)} on {PLATFORM[platform]}, from {f.clips + f.others} clips, {f.confidence} confidence</span>
              </span>
              <ArrowRight size={16} className="shrink-0 text-text-3" aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function Recent() {
  const { id } = useWorkspace()
  const events = useQuery({
    queryKey: ['org', id, 'events', 'newest'],
    queryFn: () => get(api.GET('/api/v1/orgs/{org_id}/audit-events', { params: { path: { org_id: id }, query: { limit: 6 } } })),
  })
  return (
    <Panel flush title="Recent activity" action={<More to="/w/$slug/settings/activity">Everything</More>}>
      <Loaded query={events}>
        {({ items }) => (
          <ol className="divide-y divide-line">
            {items.map((e) => (
              <Event key={e.id} event={e} />
            ))}
          </ol>
        )}
      </Loaded>
    </Panel>
  )
}

function Plan() {
  const { id } = useWorkspace()
  return (
    <Panel title="Plan and usage" action={<More to="/w/$slug/settings/usage">Details</More>}>
      <Loaded query={useQuery(usageQuery(id))}>
        {(u) => (
          <div className="grid gap-5">
            {u.items.map((i) => (
              <Meter key={i.what} label={USAGE_WORDS[i.what][0]} unit={USAGE_WORDS[i.what][1]} used={i.used} limit={i.limit} />
            ))}
          </div>
        )}
      </Loaded>
    </Panel>
  )
}

function Work() {
  const { id, can } = useWorkspace()
  const now = useQuery(dashboardQuery(id))
  const { clip } = useSearch({ from: '/inside/w/$slug/' })
  const navigate = useNavigate({ from: '/w/$slug/' })
  return (
    <Loaded query={now} rows={6}>
      {(d) => {
        if (!d.clients) return null // the first steps say what to do
        const late = d.due.filter((p) => isPast(p.due_at!))
        const working = d.stages.find((s) => s.stage === 'production')!.projects
        return (
          <>
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <Tile label="Clients" value={d.clients} to="/w/$slug/clients" />
              <Tile label="Projects in production" value={working} to="/w/$slug/projects" search={{ stage: 'production' }} />
              <Tile label="Videos" value={d.videos} to="/w/$slug/library" search={{ show: 'videos' }} />
              <Tile label="Finished clips" value={d.clips_ready} to="/w/$slug/library" search={{ status: 'ready' }} />
            </div>
            <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
              <ClipsByDay days={d.clips_by_day} />
              <NeedsYou toReview={can('review.internal') ? d.to_review : 0} videos={d.videos_failed} clips={d.clips_failed} late={late} />
              <Pipeline stages={d.stages} />
              <Due projects={d.due} />
            </div>
            {can('analytics.view') && <Works />}
            {can('analytics.view') && <Publishing />}
            {d.recent_clips.length > 0 && (
              <section>
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-lg">Newest clips</h2>
                  <More to="/w/$slug/library">Video Library</More>
                </div>
                <ClipGrid>
                  {d.recent_clips.map((c) => (
                    <ClipCard key={c.id} clip={c} showClient />
                  ))}
                </ClipGrid>
              </section>
            )}
            {(can('audit.view') || can('org.manage', 'billing.manage')) && (
              <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
                {can('audit.view') && <Recent />}
                {can('org.manage', 'billing.manage') && <Plan />}
              </div>
            )}
            {clip && <ClipView key={clip} clipId={clip} onClose={() => void navigate({ search: {}, resetScroll: false })} />}
          </>
        )
      }}
    </Loaded>
  )
}

export function Home() {
  const me = useMe()
  const { org, slug, can } = useWorkspace()
  if (can('review.client')) return <Navigate to="/w/$slug/review" params={{ slug }} replace /> // the one thing they are here for
  return (
    <Page wide title={`Hello, ${me.name}`} about={org.name}>
      <div className="grid gap-6">
        <Setup />
        {can('sources.create', 'review.internal') && <Work />}
      </div>
    </Page>
  )
}
