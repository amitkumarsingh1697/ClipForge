import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { CircleCheckBig, Film, Send } from 'lucide-react'
import { useState } from 'react'
import { clipsQuery, type Clip } from '@/lib/content'
import { clientsQuery } from '@/lib/data'
import { ago, duration, plural } from '@/lib/format'
import { approvalsQuery, type Request } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { ClientName } from '@/pages/content/ClientName'
import { titleOf } from '@/pages/content/Clips'
import { Pages } from '@/pages/content/Pages'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { cx } from '@/ui/cx'
import { Choice, Filter } from '@/ui/Filter'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'
import { SendDialog } from './SendToClient'

type Show = 'review' | 'ready' | 'client'
const SHOW: { value: Show; label: string }[] = [
  { value: 'review', label: 'In review' }, { value: 'ready', label: 'Ready for the client' }, { value: 'client', label: 'With the client' },
]
const NOTHING: Record<Show, [title: string, about: string]> = {
  review: ['Nothing waits for a decision', 'Open a finished clip and choose Send for review.'],
  ready: ['Nothing is ready to be sent', 'Clips appear here when a colleague has approved them and the client decides next.'],
  client: ['No client has anything to decide', 'Clips appear here when you have sent them to a client.'],
}

function Row({ clip, request, pick }: { clip: Clip; request?: Request; pick?: { on: boolean; toggle: () => void } }) {
  const { slug } = useWorkspace()
  return (
    <li className="flex items-center transition-colors hover:bg-surface-2">
      {pick && (
        <label className="flex min-h-11 items-center self-stretch pl-5">
          <span className="sr-only">Select {titleOf(clip)}</span>
          <input type="checkbox" checked={pick.on} onChange={pick.toggle} className="size-4.5 accent-accent" />
        </label>
      )}
      <Link to="/w/$slug/clips/$clipId/review" params={{ slug, clipId: clip.id }} className={cx('grid min-w-0 grow grid-cols-[2.5rem_minmax(0,1fr)] items-center gap-x-4 py-3 pr-5 focus-visible:outline-offset-[-2px] md:grid-cols-[2.5rem_minmax(0,1fr)_4rem_10rem]', pick ? 'pl-4' : 'pl-5')}>
        <span className="flex h-14 w-10 items-center justify-center overflow-hidden rounded-[4px] bg-canvas">
          {clip.cover_url ? <img src={clip.cover_url} alt="" loading="lazy" className="size-full object-contain" /> : <Film size={18} className="text-text-3" aria-hidden />}
        </span>
        <span className="min-w-0">
          <span className="block truncate font-medium">{titleOf(clip)}</span>
          <span className="flex text-sm text-text-2"><ClientName clientId={clip.client_id} /></span>
          {request?.note && <span className="block truncate text-sm text-text-2">{request.note}</span>}
        </span>
        <span className="tabular text-sm text-text-2 max-md:hidden">{duration(clip.duration_s)}</span>
        <span className="text-sm text-text-2 max-md:col-start-2">{request ? `${request.requested_by}, ${ago(request.created_at)}` : ago(clip.updated_at)}</span>
      </Link>
    </li>
  )
}

export function Approvals() {
  const { id, slug, can } = useWorkspace()
  const { show: chosen, client, after } = useSearch({ from: '/inside/w/$slug/approvals' })
  const show: Show = chosen ?? 'review'
  const navigate = useNavigate({ from: '/w/$slug/approvals' })
  const asked = useQuery({ ...approvalsQuery(id, { stage: show === 'client' ? 'client' : 'internal', client_id: client, cursor: after }), enabled: show !== 'ready', placeholderData: show === 'ready' ? undefined : keepPreviousData })
  const ready = useQuery({ ...clipsQuery(id, { review_status: 'internal_approved', client_id: client, cursor: after }), enabled: show === 'ready', refetchOnMount: 'always' })
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [picked, setPicked] = useState<ReadonlyMap<string, Clip>>(new Map())
  const [sending, setSending] = useState(false)
  const set = (values: { show?: Show; client?: string; after?: string }) => {
    setPicked(new Map())
    void navigate({ search: (s) => ({ ...s, after: undefined, ...values, show: values.show === 'review' ? undefined : ((values.show ?? s.show) as 'ready' | 'client' | undefined) }) })
  }
  const toggle = (c: Clip) => {
    const now = new Map(picked)
    if (!now.delete(c.id)) now.set(c.id, c)
    setPicked(now)
  }
  const first = asked.data?.items[0]
  const clips = [...picked.values()]
  const oneClient = new Set(clips.map((c) => c.client_id)).size === 1
  const maySend = can('clients.manage', 'posts.schedule')
  const nothing = client ? (
    <Empty icon={CircleCheckBig} title="Nothing here for this client" action={<Button onClick={() => set({ client: undefined })}>Show all clients</Button>} />
  ) : (
    <Empty icon={CircleCheckBig} title={NOTHING[show][0]} action={show === 'review' && <ButtonLink to="/w/$slug/library" params={{ slug }}>Open Video Library</ButtonLink>}>{NOTHING[show][1]}</Empty>
  )
  const pages = (next: string | null) => <Pages after={after} next={next} go={(cursor) => set({ after: cursor })} />
  return (
    <Page
      title="Approvals"
      about="What colleagues and clients have to decide. What waits the longest comes first."
      actions={show === 'review' && can('review.internal') && first && <ButtonLink look="primary" to="/w/$slug/clips/$clipId/review" params={{ slug, clipId: first.clip.id }}>Start reviewing</ButtonLink>}
    >
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Choice label="What to show" value={show} options={SHOW} onChange={(v) => set({ show: v })} />
        <Filter label="Client" value={client ?? ''} onChange={(v) => set({ client: v || undefined })}>
          <option value="">All clients</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </Filter>
      </div>
      <Panel flush>
        {show === 'ready' ? (
          <Loaded query={ready}>
            {({ items, next_cursor }) => (items.length ? (
              <>
                <ul className="divide-y divide-line">
                  {items.map((c) => <Row key={c.id} clip={c} pick={maySend ? { on: picked.has(c.id), toggle: () => toggle(c) } : undefined} />)}
                </ul>
                {pages(next_cursor)}
              </>
            ) : nothing)}
          </Loaded>
        ) : (
          <Loaded query={asked}>
            {({ items, next_cursor }) => (items.length ? (
              <>
                <ul className="divide-y divide-line">
                  {items.map(({ request, clip }) => <Row key={request.id} clip={clip} request={request} />)}
                </ul>
                {pages(next_cursor)}
              </>
            ) : nothing)}
          </Loaded>
        )}
      </Panel>
      {clips.length > 0 && (
        <div role="region" aria-label="Selected clips" className="animate-dialog sticky bottom-4 z-20 mx-auto mt-6 flex w-fit flex-wrap items-center gap-3 rounded-panel border border-line bg-surface-3 py-2 pr-2 pl-4 shadow-float max-md:bottom-18">
          <span className="font-medium">{plural(clips.length, 'clip')} selected</span>
          {oneClient ? <Button look="primary" icon={Send} onClick={() => setSending(true)}>Send to the client</Button> : <span className="text-text-2">Choose clips of one client</span>}
          <Button look="ghost" onClick={() => setPicked(new Map())}>Clear</Button>
        </div>
      )}
      {sending && (
        <SendDialog
          clientId={clips[0]!.client_id}
          clips={clips}
          onClose={() => {
            setSending(false)
            if (ready.data && !clips.some((c) => ready.data.items.some((i) => i.id === c.id))) setPicked(new Map())
          }}
        />
      )}
    </Page>
  )
}
