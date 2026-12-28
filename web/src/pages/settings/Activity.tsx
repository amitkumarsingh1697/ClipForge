import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { ScrollText } from 'lucide-react'
import { api, get } from '@/api/client'
import { ACTIONS, actor, subject } from '@/lib/activity'
import { clientsQuery } from '@/lib/data'
import { ago, dateTime } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Empty, Loaded, Panel } from '@/ui/Page'

export function Activity() {
  const { id, org } = useWorkspace()
  const clients = useQuery(clientsQuery(id)).data ?? []
  const events = useInfiniteQuery({
    queryKey: ['org', id, 'events'],
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) =>
      get(api.GET('/api/v1/orgs/{org_id}/audit-events', { params: { path: { org_id: id }, query: { cursor: pageParam, limit: 50 } } })),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  })
  return (
    <Panel flush title="Activity log">
      <Loaded query={events} rows={8}>
        {({ pages }) => {
          const items = pages.flatMap((p) => p.items)
          if (!items.length) return <Empty icon={ScrollText} title="Nothing has happened yet" />
          return (
            <>
              <ol className="divide-y divide-line">
                {items.map((e) => {
                  const name = subject(e)
                  const client = e.subject_type !== 'client' && clients.find((c) => c.id === e.client_id)
                  return (
                    <li key={e.id} className="flex items-baseline justify-between gap-4 px-5 py-2.5">
                      <p className="min-w-0 break-words text-text-2">
                        <span className="font-medium text-text" title={e.actor_label}>{actor(e.actor_label)}</span> {ACTIONS[e.action] ?? e.action}
                        {name && <span className="text-text"> {name}</span>}
                        {client && <span className="text-text-3"> for {client.name}</span>}
                      </p>
                      <time dateTime={e.occurred_at} title={dateTime(e.occurred_at, org.timezone)} className="shrink-0 text-sm text-text-3">
                        {ago(e.occurred_at)}
                      </time>
                    </li>
                  )
                })}
              </ol>
              {events.hasNextPage && (
                <div className="border-t border-line p-3 text-center">
                  <Button look="ghost" busy={events.isFetchingNextPage} onClick={() => void events.fetchNextPage()}>
                    Show older
                  </Button>
                </div>
              )}
            </>
          )
        }}
      </Loaded>
    </Panel>
  )
}
