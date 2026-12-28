import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { CalendarClock, CalendarDays, ChevronLeft, ChevronRight, CircleAlert, Film } from 'lucide-react'
import { useEffect, useState, type DragEvent } from 'react'
import { campaignsQuery } from '@/lib/campaigns'
import { clipsQuery, type Clip } from '@/lib/content'
import { clientsQuery } from '@/lib/data'
import { addDays, addMonths, dayOf, groupBy, moment, monday, month, plural, timeOf } from '@/lib/format'
import { crowded, POST_STATUS, postsQuery, postStatus, useMove, type Post, type PostStatus } from '@/lib/posts'
import { approvalsQuery } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { PLATFORM, type Platform } from '@/lib/social'
import { ClientName } from '@/pages/content/ClientName'
import { titleOf } from '@/pages/content/Clips'
import { Button, IconButton } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Choice, Filter } from '@/ui/Filter'
import { Empty, Failure, Loaded, Page, Panel, Skeleton } from '@/ui/Page'
import { TestMode } from '@/ui/TestMode'
import { PostDialog, PostState, useZone } from './PostView'
import { ScheduleDialog } from './Schedule'

type View = 'month' | 'week' | 'list'
const CLIP = 'text/clipforge-clip', POST = 'text/clipforge-post'
const TONE = { wait: 'border-l-info', busy: 'border-l-info', good: 'border-l-success', warn: 'border-l-warning', bad: 'border-l-danger', off: 'border-l-line-strong' }
const named = (day: string, options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', ...options }).format(new Date(`${day}T00:00:00Z`))
const wide = '(min-width: 48rem)'

/** A month or a week does not fit on a phone, so there it is always the list. */
function useWide() {
  const [fits, setFits] = useState(() => matchMedia(wide).matches)
  useEffect(() => {
    const query = matchMedia(wide)
    const changed = () => setFits(query.matches)
    query.addEventListener('change', changed)
    return () => query.removeEventListener('change', changed)
  }, [])
  return fits
}

function Item({ post, zone, close, full, onOpen }: { post: Post; zone: string; close: boolean; full?: boolean; onOpen: () => void }) {
  const { can } = useWorkspace()
  const status = postStatus(post)
  const bad = status.tone === 'bad' || status.tone === 'warn' || close
  const movable = post.status === 'scheduled' && can('posts.schedule')
  return (
    // Its dialog has the same change of time for the keyboard and for touch
    <button
      type="button"
      onClick={onOpen}
      draggable={movable}
      onDragStart={(e) => {
        e.dataTransfer.setData(POST, post.id)
        e.dataTransfer.effectAllowed = 'move'
      }}
      className={cx('w-full rounded-[5px] border border-l-3 border-line bg-surface-2 px-2 py-1 text-left text-sm transition-colors hover:border-line-strong', TONE[status.tone], movable && 'cursor-grab')}
    >
      <span className="flex items-center gap-1.5">
        <span className="tabular font-medium">{timeOf(post.at, zone)}</span>
        <span className="truncate">{post.title ?? 'Clip'}</span>
        {bad && <CircleAlert size={13} className={cx('ml-auto shrink-0', status.tone === 'bad' ? 'text-danger' : 'text-warning')} aria-hidden />}
      </span>
      <span className="block truncate text-text-2">{PLATFORM[post.platform]}</span>
      {full && <span className="flex truncate text-text-2"><ClientName clientId={post.client_id} /></span>}
      <span className={full ? 'block text-text-2' : 'sr-only'}>{status.text}{close && ', less than an hour from another post on this account'}</span>
    </button>
  )
}

function Day({ day, today, dim, posts, zone, close, full, onOpen, onDrop, onMore }: {
  day: string; today: string; dim: boolean; posts: Post[]; zone: string; close: Set<string>; full: boolean
  onOpen: (p: Post) => void; onDrop: (e: DragEvent, day: string) => void; onMore: () => void
}) {
  const [over, setOver] = useState(false)
  const few = full ? posts : posts.slice(0, posts.length > 3 ? 2 : 3)
  return (
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <li
      aria-label={named(day, { weekday: 'long', day: 'numeric', month: 'long' })}
      onDragOver={(e) => {
        if (day < today || !e.dataTransfer.types.some((t) => t === POST || t === CLIP)) return
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node | null) && setOver(false)}
      onDrop={(e) => {
        setOver(false)
        onDrop(e, day)
      }}
      className={cx('flex min-w-0 flex-col gap-1 p-1.5', full ? 'min-h-80' : 'min-h-30', dim && 'bg-canvas', over && 'bg-accent/15')}
    >
      <span aria-hidden className={cx('tabular mb-0.5 flex size-6 items-center justify-center self-end rounded-full text-sm', day === today ? 'bg-accent font-semibold text-white' : dim ? 'text-text-3' : 'text-text-2')}>{Number(day.slice(8))}</span>
      {few.map((p) => <Item key={p.id} post={p} zone={zone} close={close.has(p.id)} full={full} onOpen={() => onOpen(p)} />)}
      {few.length < posts.length && <button type="button" onClick={onMore} className="rounded-control px-2 py-0.5 text-left text-sm text-accent-text underline">{posts.length - few.length} more</button>}
    </li>
  )
}

function List({ posts, zone, close, onOpen }: { posts: Post[]; zone: string; close: Set<string>; onOpen: (p: Post) => void }) {
  const days = Object.entries(groupBy(posts, (p) => dayOf(p.at, zone)))
  return (
    <div className="divide-y divide-line">
      {days.map(([day, items]) => (
        <section key={day} aria-label={named(day, { weekday: 'long', day: 'numeric', month: 'long' })} className="grid gap-x-6 gap-y-2 px-5 py-4 md:grid-cols-[10rem_minmax(0,1fr)]">
          <h2 className="font-sans text-base font-medium">{named(day, { weekday: 'short', day: 'numeric', month: 'short' })}</h2>
          <ul className="grid gap-1">
            {items.map((p) => (
              <li key={p.id}>
                <button type="button" onClick={() => onOpen(p)} className="grid w-full grid-cols-[3.5rem_minmax(0,1fr)] items-center gap-x-3 rounded-control px-2 py-1.5 text-left hover:bg-surface-2 md:grid-cols-[3.5rem_minmax(0,1fr)_11rem_11rem]">
                  <span className="tabular">{timeOf(p.at, zone)}</span>
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{p.title ?? 'Clip'}</span>
                    <span className="flex text-sm text-text-2"><ClientName clientId={p.client_id} /></span>
                  </span>
                  <span className="truncate text-sm text-text-2 max-md:col-start-2">{PLATFORM[p.platform]}, {p.account}</span>
                  <span className="max-md:col-start-2"><PostState post={p} />{close.has(p.id) && <span className="block text-sm text-warning">Close to another post</span>}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

/** Approved clips that nobody has planned. They can be dragged onto a day. */
function Unplanned({ client, onPick }: { client?: string; onPick: (c: Clip) => void }) {
  const { id } = useWorkspace()
  const clips = useQuery(clipsQuery(id, { review_status: 'approved', unplanned: true, client_id: client, limit: 30 }))
  return (
    <Panel title="Approved, not scheduled" flush>
      {clips.error ? <Failure error={clips.error} retry={() => void clips.refetch()} /> : !clips.data ? <Skeleton rows={3} /> : !clips.data.items.length ? <p className="px-5 py-4 text-text-2">Nothing is waiting.</p> : (
        <ul className="max-h-120 divide-y divide-line overflow-y-auto">
          {clips.data.items.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                draggable
                onDragStart={(e) => {
                  e.dataTransfer.setData(CLIP, c.id)
                  e.dataTransfer.effectAllowed = 'move'
                }}
                onClick={() => onPick(c)}
                className="flex w-full cursor-grab items-center gap-3 px-5 py-2.5 text-left hover:bg-surface-2 focus-visible:outline-offset-[-2px]"
              >
                <span className="flex h-12 w-8 shrink-0 items-center justify-center overflow-hidden rounded-[4px] bg-canvas">
                  {c.cover_url ? <img src={c.cover_url} alt="" draggable={false} loading="lazy" className="size-full object-contain" /> : <Film size={16} className="text-text-3" aria-hidden />}
                </span>
                <span className="min-w-0">
                  <span className="block truncate font-medium">{titleOf(c)}</span>
                  <span className="flex text-sm text-text-2"><ClientName clientId={c.client_id} /></span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

export function Calendar() {
  const { id, slug, can } = useWorkspace()
  const search = useSearch({ from: '/inside/w/$slug/calendar' })
  const navigate = useNavigate({ from: '/w/$slug/calendar' })
  const { client, campaign, platform, status } = search
  const fits = useWide()
  const view: View = fits ? (search.view ?? 'month') : 'list'
  const zone = useZone(client)
  const [opened] = useState(() => new Date().toISOString())
  const today = dayOf(opened, zone)
  const day = search.day ?? today
  const days = view === 'month' ? month(day) : Array.from({ length: view === 'week' ? 7 : 31 }, (_, i) => addDays(view === 'week' ? monday(day) : day, i))
  const start = moment(days[0]!, '00:00', zone), end = moment(addDays(days.at(-1)!, 1), '00:00', zone)
  const posts = useQuery({ ...postsQuery(id, { start, end, client_id: client, campaign_id: campaign, platform, status }), placeholderData: keepPreviousData })
  const clients = useQuery(clientsQuery(id)).data ?? []
  const campaigns = useQuery(campaignsQuery(id, { client_id: client, limit: 100 })).data?.items ?? []
  const waiting = useQuery(approvalsQuery(id, { client_id: client })).data
  const move = useMove(zone)
  const [planning, setPlanning] = useState<{ clip: Clip; day?: string } | null>(null)
  const unplanned = useQuery({ ...clipsQuery(id, { review_status: 'approved', unplanned: true, client_id: client, limit: 30 }), enabled: can('posts.schedule') }).data
  const set = (values: Partial<typeof search>) => void navigate({ search: (s) => ({ ...s, ...values }), replace: 'post' in values })
  const go = (n: number) => set({ day: view === 'month' ? addMonths(day, n) : addDays(day, n * (view === 'week' ? 7 : 31)) })
  const items = posts.data?.items ?? []
  const byDay = groupBy(items, (p) => dayOf(p.at, zone))
  const close = crowded(items)
  const open = items.find((p) => p.id === search.post)
  const filtered = client || campaign || platform || status

  function drop(e: DragEvent, to: string) {
    const post = items.find((p) => p.id === e.dataTransfer.getData(POST))
    const clip = unplanned?.items.find((c) => c.id === e.dataTransfer.getData(CLIP))
    if (!post && !clip) return
    e.preventDefault()
    if (clip) setPlanning({ clip, day: to })
    else if (post && dayOf(post.at, zone) !== to) move.mutate({ post, at: moment(to, timeOf(post.at, zone), zone) })
  }

  const title = view === 'month' ? named(day, { month: 'long', year: 'numeric' }) : `${named(days[0]!, { day: 'numeric', month: 'short' })} to ${named(days.at(-1)!, { day: 'numeric', month: 'short', year: 'numeric' })}`
  return (
    <Page title="Calendar" about={`What goes out when. Times are in ${zone}.`}>
      {posts.data?.test_mode && <TestMode />}
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-1">
          <IconButton icon={ChevronLeft} label="Earlier" onClick={() => go(-1)} />
          <IconButton icon={ChevronRight} label="Later" onClick={() => go(1)} />
          <Button look="ghost" onClick={() => set({ day: undefined })}>Today</Button>
        </div>
        <h2 aria-live="polite" className="min-w-44 text-lg">{title}</h2>
        {fits && <Choice label="View" value={view} options={[{ value: 'month', label: 'Month' }, { value: 'week', label: 'Week' }, { value: 'list', label: 'List' }]} onChange={(v) => set({ view: v === 'month' ? undefined : v })} />}
      </div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Filter label="Client" value={client ?? ''} onChange={(v) => set({ client: v || undefined, campaign: undefined })}>
          <option value="">All clients</option>
          {clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Filter>
        <Filter label="Campaign" value={campaign ?? ''} onChange={(v) => set({ campaign: v || undefined })}>
          <option value="">All campaigns</option>
          {campaigns.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Filter>
        <Filter label="Platform" value={platform ?? ''} onChange={(v) => set({ platform: (v || undefined) as Platform | undefined })}>
          <option value="">All platforms</option>
          {Object.entries(PLATFORM).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
        </Filter>
        <Filter label="Status" value={status ?? ''} onChange={(v) => set({ status: (v || undefined) as PostStatus | undefined })}>
          <option value="">Not cancelled</option>
          {Object.entries(POST_STATUS).map(([k, { text }]) => <option key={k} value={k}>{text}</option>)}
        </Filter>
        {waiting && waiting.items.length > 0 && (
          <Link to="/w/$slug/approvals" params={{ slug }} search={{ client }} className="inline-flex items-center gap-1.5 text-warning underline">
            <CalendarClock size={16} aria-hidden /> {plural(waiting.items.length, 'clip')}{waiting.next_cursor ? ' or more' : ''} still to be approved
          </Link>
        )}
      </div>
      <div className={cx('grid items-start gap-6', can('posts.schedule') && 'xl:grid-cols-[minmax(0,1fr)_17rem]')}>
        <Panel flush>
          {posts.data?.more && <p className="border-b border-line px-5 py-2.5 text-warning">There are more posts than fit here. Choose a client or a shorter time.</p>}
          {view === 'list' ? (
            <Loaded query={posts}>
              {() => (items.length ? <List posts={items} zone={zone} close={close} onOpen={(p) => set({ post: p.id })} /> : (
                <Empty icon={CalendarDays} title="Nothing goes out in this time" action={filtered && <Button onClick={() => set({ client: undefined, campaign: undefined, platform: undefined, status: undefined })}>Clear filters</Button>}>
                  Open an approved clip and choose Schedule.
                </Empty>
              ))}
            </Loaded>
          ) : posts.error ? <Failure error={posts.error} retry={() => void posts.refetch()} /> : (
            <>
              <div aria-hidden className="grid grid-cols-7 border-b border-line">
                {days.slice(0, 7).map((d) => <span key={d} className="px-2 py-2 text-right text-sm text-text-2">{named(d, { weekday: 'short' })}</span>)}
              </div>
              <ol aria-label={title} aria-busy={posts.isPending} className="grid grid-cols-7 [&>li]:border-line [&>li:not(:nth-child(7n))]:border-r [&>li:not(:nth-last-child(-n+7))]:border-b">
                {days.map((d) => (
                  <Day key={d} day={d} today={today} dim={view === 'month' && d.slice(0, 7) !== day.slice(0, 7)} posts={byDay[d] ?? []} zone={zone} close={close} full={view === 'week'} onOpen={(p) => set({ post: p.id })} onDrop={drop} onMore={() => set({ view: 'week', day: d })} />
                ))}
              </ol>
            </>
          )}
        </Panel>
        {can('posts.schedule') && <Unplanned client={client} onPick={(clip) => setPlanning({ clip })} />}
      </div>
      {open && <PostDialog post={open} onClose={() => set({ post: undefined })} />}
      {planning && <ScheduleDialog {...planning} onClose={() => setPlanning(null)} />}
    </Page>
  )
}
