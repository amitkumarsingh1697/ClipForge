import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useNavigate, useSearch } from '@tanstack/react-router'
import { Combine, Film, LayoutGrid, List, Trash2, Video, X } from 'lucide-react'
import { useCallback, useState } from 'react'
import { clipsQuery, REVIEW, sourcesQuery } from '@/lib/content'
import { clientsQuery } from '@/lib/data'
import { date, plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { Confirm } from '@/ui/Dialog'
import { Choice, Filter } from '@/ui/Filter'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'
import { SearchBox } from '@/ui/Search'
import { ClipCard, ClipGrid, ClipRow } from './Clips'
import { ClipView } from './ClipView'
import { useDeleteClips } from './jobs'
import { JoinClips } from './JoinClips'
import { Pages } from './Pages'
import { SourceRow } from './Sources'

const VIEW = 'clipforge.library'
const STATUSES = { ready: 'Finished', rendering: 'Being made', queued: 'Waiting', failed: 'Failed' }
const REVIEWS = (Object.keys(REVIEW) as (keyof typeof REVIEW)[]).filter((r) => r !== 'draft')
const VIDEO_STATUSES = { ready: 'Done', processing: 'Being searched', pending: 'Waiting', failed: 'Failed', expired: 'Original deleted' }
const clipStatuses = Object.keys(STATUSES) as (keyof typeof STATUSES)[]
const videoStatuses = Object.keys(VIDEO_STATUSES) as (keyof typeof VIDEO_STATUSES)[]

export function Library() {
  const { id, slug, can } = useWorkspace()
  const search = useSearch({ from: '/inside/w/$slug/library' })
  const navigate = useNavigate({ from: '/w/$slug/library' })
  const { client, q, after, clip } = search
  const videos = search.show === 'videos'
  const filters = { client_id: client, q, cursor: after }
  // At most 48 cards are in the page, however many clips there are
  const clips = useQuery({ ...clipsQuery(id, { ...filters, render_status: clipStatuses.find((x) => x === search.status), review_status: REVIEWS.find((x) => x === search.status), made_on: search.day, limit: 48 }), enabled: !videos, placeholderData: keepPreviousData })
  const sources = useQuery({ ...sourcesQuery(id, { ...filters, status: videoStatuses.find((x) => x === search.status), limit: 50 }), enabled: videos, placeholderData: keepPreviousData })
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [view, setView] = useState<'grid' | 'list'>(() => (localStorage.getItem(VIEW) === 'list' ? 'list' : 'grid'))
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const [asking, setAsking] = useState(false)
  const [joining, setJoining] = useState(false)
  const none = () => setPicked(new Set())
  const remove = useDeleteClips(() => {
    setAsking(false)
    none()
  })
  const pick = useCallback((clipId: string) => setPicked((now) => {
    const next = new Set(now)
    if (!next.delete(clipId)) next.add(clipId)
    return next
  }), [])
  const set = (values: Partial<typeof search>) => {
    none()
    void navigate({ search: (s) => ({ ...s, after: undefined, ...values }), replace: 'q' in values })
  }
  const filtered = !!(client || q || search.status || search.day)
  const clear = <Button onClick={() => set({ client: undefined, q: undefined, status: undefined, day: undefined })}>Clear filters</Button>
  const toPage = (cursor?: string) => {
    none()
    void navigate({ search: (s) => ({ ...s, after: cursor }) })
  }
  const onPick = can('clips.edit') ? pick : undefined
  // In the order in which they were selected
  const chosen = [...picked].flatMap((x) => clips.data?.items.find((c) => c.id === x) ?? [])
  const joinable = chosen.length > 1 && chosen.every((c) => c.project_id === chosen[0]!.project_id && c.version > 0 && !c.joined)
  return (
    <Page wide title="Video Library" about="Every clip and every original video, of all clients you work on.">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Choice
          label="What to show"
          value={videos ? 'videos' : 'clips'}
          options={[{ value: 'clips', label: 'Clips' }, { value: 'videos', label: 'Original videos' }]}
          onChange={(v) => set({ show: v === 'videos' ? v : undefined, status: undefined, day: undefined })}
        />
        <SearchBox label={videos ? 'Find a video' : 'Find a clip'} value={q ?? ''} onFind={(text) => set({ q: text || undefined })} />
        <Filter label="Client" value={client ?? ''} onChange={(v) => set({ client: v || undefined })}>
          <option value="">All clients</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </Filter>
        <Filter label="Status" value={search.status ?? ''} onChange={(v) => set({ status: (v || undefined) as typeof search.status })}>
          <option value="">Any status</option>
          {Object.entries(videos ? VIDEO_STATUSES : STATUSES).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
          {!videos && (
            <optgroup label="Review">
              {REVIEWS.map((r) => (
                <option key={r} value={r}>{REVIEW[r].text}</option>
              ))}
            </optgroup>
          )}
        </Filter>
        {search.day && (
          <Button icon={X} onClick={() => set({ day: undefined })}>
            Made on {date(`${search.day}T12:00:00Z`, 'UTC')}
          </Button>
        )}
        {!videos && (
          <>
            <div className="sm:ml-auto">
              <Choice
                label="View"
                value={view}
                options={[{ value: 'grid', label: <LayoutGrid size={16} aria-hidden />, name: 'Grid' }, { value: 'list', label: <List size={16} aria-hidden />, name: 'List' }]}
                onChange={(v) => {
                  localStorage.setItem(VIEW, v)
                  setView(v)
                }}
              />
            </div>
          </>
        )}
      </div>
      {videos ? (
        <Panel flush>
          <Loaded query={sources}>
            {({ items, next_cursor }) =>
              items.length ? (
                <>
                  <ul className="divide-y divide-line">
                    {items.map((s) => (
                      <SourceRow key={s.id} source={s} showClient />
                    ))}
                  </ul>
                  <Pages after={after} next={next_cursor} go={toPage} />
                </>
              ) : filtered ? (
                <Empty icon={Video} title="No video matches" action={clear} />
              ) : (
                <Empty icon={Video} title="No videos yet" action={<ButtonLink to="/w/$slug/projects" params={{ slug }}>Open Content Studio</ButtonLink>}>
                  Upload a long video in one of your projects.
                </Empty>
              )
            }
          </Loaded>
        </Panel>
      ) : (
        <Loaded query={clips}>
          {({ items, next_cursor }) =>
            items.length ? (
              <>
                {view === 'grid' ? (
                  <ClipGrid>
                    {items.map((c) => (
                      <ClipCard key={c.id} clip={c} showClient picked={picked.has(c.id)} onPick={onPick} />
                    ))}
                  </ClipGrid>
                ) : (
                  <Panel flush>
                    <ul className="divide-y divide-line">
                      {items.map((c) => (
                        <ClipRow key={c.id} clip={c} showClient picked={picked.has(c.id)} onPick={onPick} />
                      ))}
                    </ul>
                  </Panel>
                )}
                <div className="mt-4">
                  <Pages after={after} next={next_cursor} go={toPage} />
                </div>
              </>
            ) : (
              <Panel flush>
                {filtered ? (
                  <Empty icon={Film} title="No clip matches" action={clear} />
                ) : (
                  <Empty icon={Film} title="No clips yet" action={<ButtonLink to="/w/$slug/projects" params={{ slug }}>Open Content Studio</ButtonLink>}>
                    Clips appear here as soon as ClipForge has found the best moments of a video.
                  </Empty>
                )}
              </Panel>
            )
          }
        </Loaded>
      )}
      {picked.size > 0 && (
        <div role="region" aria-label="Selected clips" className="animate-dialog sticky bottom-4 z-20 mx-auto mt-6 flex w-fit items-center gap-3 rounded-panel border border-line bg-surface-3 py-2 pr-2 pl-4 shadow-float max-md:bottom-18">
          <span className="font-medium">{plural(picked.size, 'clip')} selected</span>
          {joinable && <Button icon={Combine} onClick={() => setJoining(true)}>Join</Button>}
          <Button look="danger" icon={Trash2} onClick={() => setAsking(true)}>Delete</Button>
          <Button look="ghost" onClick={none}>Clear</Button>
        </div>
      )}
      {joining && (
        <JoinClips
          clips={chosen}
          onClose={() => setJoining(false)}
          onDone={() => {
            setJoining(false)
            none()
          }}
        />
      )}
      {asking && (
        <Confirm title={`Delete ${plural(picked.size, 'clip')}?`} action="Delete" busy={remove.isPending} error={remove.error} onConfirm={() => remove.mutate([...picked])} onClose={() => setAsking(false)}>
          All their versions are deleted. This can't be undone.
        </Confirm>
      )}
      {clip && <ClipView key={clip} clipId={clip} onClose={() => void navigate({ search: (s) => ({ ...s, clip: undefined }), resetScroll: false })} />}
    </Page>
  )
}
