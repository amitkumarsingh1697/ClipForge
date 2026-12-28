import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { CircleCheckBig, Film } from 'lucide-react'
import { clientsQuery } from '@/lib/data'
import { ago, duration } from '@/lib/format'
import { approvalsQuery } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { ClientName } from '@/pages/content/ClientName'
import { titleOf } from '@/pages/content/Clips'
import { Pages } from '@/pages/content/Pages'
import { Button, ButtonLink } from '@/ui/Button'
import { Filter } from '@/ui/Filter'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'

export function Approvals() {
  const { id, slug, can } = useWorkspace()
  const { client, after } = useSearch({ from: '/inside/w/$slug/approvals' })
  const navigate = useNavigate({ from: '/w/$slug/approvals' })
  const waiting = useQuery({ ...approvalsQuery(id, { stage: 'internal', client_id: client, cursor: after }), placeholderData: keepPreviousData })
  const clients = useQuery(clientsQuery(id)).data ?? []
  const first = waiting.data?.items[0]
  return (
    <Page
      title="Approvals"
      about="Clips that wait for a decision. The one that waits the longest comes first."
      actions={can('review.internal') && first && <ButtonLink look="primary" to="/w/$slug/clips/$clipId/review" params={{ slug, clipId: first.clip.id }}>Start reviewing</ButtonLink>}
    >
      <div className="mb-4">
        <Filter label="Client" value={client ?? ''} onChange={(v) => void navigate({ search: { client: v || undefined } })}>
          <option value="">All clients</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </Filter>
      </div>
      <Panel flush>
        <Loaded query={waiting}>
          {({ items, next_cursor }) =>
            items.length ? (
              <>
                <ul className="divide-y divide-line">
                  {items.map(({ request, clip }) => (
                    <li key={request.id}>
                      <Link to="/w/$slug/clips/$clipId/review" params={{ slug, clipId: clip.id }} className="grid grid-cols-[2.5rem_minmax(0,1fr)] items-center gap-x-4 px-5 py-3 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px] md:grid-cols-[2.5rem_minmax(0,1fr)_4rem_10rem]">
                        <span className="flex h-14 w-10 items-center justify-center overflow-hidden rounded-[4px] bg-canvas">
                          {clip.cover_url ? <img src={clip.cover_url} alt="" loading="lazy" className="size-full object-contain" /> : <Film size={18} className="text-text-3" aria-hidden />}
                        </span>
                        <span className="min-w-0">
                          <span className="block truncate font-medium">{titleOf(clip)}</span>
                          <span className="flex text-sm text-text-2"><ClientName clientId={clip.client_id} /></span>
                          {request.note && <span className="block truncate text-sm text-text-2">{request.note}</span>}
                        </span>
                        <span className="tabular text-sm text-text-2 max-md:hidden">{duration(clip.duration_s)}</span>
                        <span className="text-sm text-text-2 max-md:col-start-2">{request.requested_by}, {ago(request.created_at)}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
                <Pages after={after} next={next_cursor} go={(cursor) => void navigate({ search: (s) => ({ ...s, after: cursor }) })} />
              </>
            ) : client ? (
              <Empty icon={CircleCheckBig} title="Nothing waits for this client" action={<Button onClick={() => void navigate({ search: {} })}>Show all clients</Button>} />
            ) : (
              <Empty icon={CircleCheckBig} title="Nothing waits for a decision" action={<ButtonLink to="/w/$slug/library" params={{ slug }}>Open Video Library</ButtonLink>}>
                Open a finished clip and choose Send for review.
              </Empty>
            )
          }
        </Loaded>
      </Panel>
    </Page>
  )
}
