import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Check } from 'lucide-react'
import { Link, type LinkProps } from '@tanstack/react-router'
import { sourcesQuery } from '@/lib/content'
import { choiceQuery, clientsQuery, invitationsQuery, membersQuery } from '@/lib/data'
import { useMe, useWorkspace } from '@/lib/session'
import { cx } from '@/ui/cx'
import { Page, Panel } from '@/ui/Page'

type StepProps = { done: boolean | undefined; title: string; children: string; to: LinkProps['to'] }

function Step({ done, title, children, to }: StepProps) {
  const { slug } = useWorkspace()
  return (
    <li>
      <Link to={to} params={{ slug } as never} className="group flex items-center gap-4 px-5 py-4 transition-colors hover:bg-surface-2">
        <span className={cx('flex size-6 shrink-0 items-center justify-center rounded-full border', done ? 'border-success text-success' : 'border-line-strong')}>
          {done && <Check size={14} strokeWidth={3} aria-label="Done" />}
        </span>
        <span className="min-w-0 grow">
          <span className="font-medium">{title}</span>
          <span className="block text-text-2">{children}</span>
        </span>
        <ArrowRight size={18} className="shrink-0 text-text-3 transition-transform duration-150 group-hover:translate-x-0.5" aria-hidden />
      </Link>
    </li>
  )
}

/** What a new workspace still needs. Each tick is read from the workspace itself. */
function Setup() {
  const { id, can } = useWorkspace()
  const team = can('members.manage')
  const org = can('org.manage')
  const members = useQuery({ ...membersQuery(id), enabled: team }).data
  const invited = useQuery({ ...invitationsQuery(id), enabled: team }).data
  const choice = useQuery({ ...choiceQuery(id), enabled: org }).data
  const clients = useQuery(clientsQuery(id)).data
  const videos = useQuery(sourcesQuery(id, { limit: 1 })).data
  if (!team && !org) return null
  return (
    <Panel flush title="Set up your workspace">
      <ul className="divide-y divide-line">
        {can('clients.create') && (
          <Step done={clients && clients.length > 0} title="Add your first client" to="/w/$slug/clients">
            Their brand, videos and clips stay separate from everyone else's.
          </Step>
        )}
        {org && (
          <Step done={choice && !!choice.provider} title="Connect an AI provider" to="/w/$slug/settings/ai">
            It writes titles, hooks and descriptions, and helps to pick the best moments.
          </Step>
        )}
        {team && (
          <Step done={members && invited && members.length + invited.length > 1} title="Invite your team" to="/w/$slug/team">
            Editors see only the clients they are assigned to.
          </Step>
        )}
        <Step done={videos && videos.items.length > 0} title="Upload a long video" to="/w/$slug/projects">
          ClipForge finds the best moments and makes the clips in the client's brand.
        </Step>
      </ul>
    </Panel>
  )
}

export function Home() {
  const me = useMe()
  const { org } = useWorkspace()
  return (
    <Page title={`Hello, ${me.name}`} about={org.name}>
      <Setup />
    </Page>
  )
}
