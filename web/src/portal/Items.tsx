import { useMutation } from '@tanstack/react-query'
import { ArrowLeft, ArrowRight, Check, Pencil } from 'lucide-react'
import { useRef, useState } from 'react'
import type { Schemas } from '@/api/client'
import { dateTime, duration } from '@/lib/format'
import { Texts } from '@/pages/content/Texts'
import { SHAPE } from '@/pages/content/shape'
import { Button } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Dialog } from '@/ui/Dialog'
import { Checkbox, FormError, TextArea } from '@/ui/Field'
import { Status } from '@/ui/Status'

export type PortalPage = Schemas['PortalPage']
export type Item = Schemas['PortalItem']

export type Portal = {
  decide: (request_id: string, body: Schemas['NewDecision']) => Promise<unknown>
  comment: (request_id: string, body: Schemas['NewPortalComment']) => Promise<unknown>
  refresh: () => void
  /** Runs this once it is clear who is there. */
  sure: (then: () => void) => void
}

const STATUS: Record<Item['status'], Parameters<typeof Status>[0]> = {
  pending: { tone: 'wait', children: 'Waiting for you' },
  approved: { tone: 'good', children: 'Approved' },
  changes_requested: { tone: 'warn', children: 'Changes requested' },
  rejected: { tone: 'bad', children: 'Rejected' },
  superseded: { tone: 'off', children: 'Changed since' },
  cancelled: { tone: 'off', children: 'Taken back' },
}

// Every answer has new links to the same videos. Keeping the first ones for a while keeps the player going
const links = new Map<string, { video: string | null; cover: string | null; until: number }>()
export function steady<T extends PortalPage>(page: T): T {
  return {
    ...page,
    items: page.items.map((i) => {
      if (!i.video_url) return i
      const known = links.get(i.request_id)
      if (known && known.until > Date.now()) return { ...i, video_url: known.video, cover_url: known.cover }
      links.set(i.request_id, { video: i.video_url, cover: i.cover_url, until: Date.now() + 8 * 60_000 })
      return i
    }),
  }
}

function Decision({ item, portal, next }: { item: Item; portal: Portal; next: () => void }) {
  const [saying, setSaying] = useState<'changes_requested' | 'rejected' | null>(null)
  const decide = useMutation({
    mutationFn: ({ decision, reason }: { decision: Schemas['NewDecision']['decision']; reason?: string }) =>
      portal.decide(item.request_id, { decision, reason: reason ?? null, content_hash: item.content_hash }),
    onSuccess: () => {
      setSaying(null)
      next()
    },
    onError: portal.refresh, // most likely it was changed or decided by someone else
  })
  if (item.decision) {
    return (
      <div className="grid gap-1">
        <Status {...STATUS[item.status]} />
        {item.decision.reason && <p className="break-words whitespace-pre-wrap">{item.decision.reason}</p>}
        <p className="text-sm text-text-2">{item.decision.by}, {dateTime(item.decision.at)}</p>
      </div>
    )
  }
  if (item.status !== 'pending') return <p className="text-text-2">This video was changed after it was sent to you, so there is nothing to decide here. You will get a new link for the new version.</p>
  return (
    <div className="grid gap-3">
      {!saying && <FormError error={decide.error} />}
      <div className="flex flex-wrap gap-2">
        <Button look="primary" icon={Check} className="h-11 grow" busy={decide.isPending && !saying} onClick={() => portal.sure(() => decide.mutate({ decision: 'approved' }))}>Approve</Button>
        <Button icon={Pencil} className="h-11 grow" onClick={() => portal.sure(() => setSaying('changes_requested'))}>Request changes</Button>
      </div>
      <button type="button" className="min-h-8 justify-self-start text-sm text-text-2 underline hover:text-text" onClick={() => portal.sure(() => setSaying('rejected'))}>I don't want this video at all</button>
      {saying && (
        <Dialog
          title={saying === 'rejected' ? 'Reject this video' : 'Request changes'}
          onClose={() => {
            setSaying(null)
            decide.reset()
          }}
        >
          <form
            className="grid gap-5"
            onSubmit={(e) => {
              e.preventDefault()
              if (!decide.isPending) decide.mutate({ decision: saying, reason: String(new FormData(e.currentTarget).get('reason')) })
            }}
          >
            <TextArea name="reason" label={saying === 'rejected' ? 'Why not?' : 'What should change?'} rows={5} required maxLength={2000} />
            <FormError error={decide.error} />
            <Button type="submit" look="primary" className="h-11" busy={decide.isPending}>{saying === 'rejected' ? 'Reject this video' : 'Send'}</Button>
          </form>
        </Dialog>
      )}
    </div>
  )
}

function Comments({ item, portal, now, seek, pause }: { item: Item; portal: Portal; now: number; seek: (t: number) => void; pause: () => void }) {
  const [text, setText] = useState('')
  const [timed, setTimed] = useState(true)
  const send = useMutation({
    mutationFn: () => portal.comment(item.request_id, { body: text.trim(), at_s: timed ? Math.round(now * 100) / 100 : null }),
    onSuccess: () => setText(''),
  })
  const open = item.status !== 'superseded' && item.status !== 'cancelled'
  const first = item.comments.filter((c) => !c.parent_id)
  if (!open && !first.length) return null
  const said = (c: Item['comments'][number]) => (
    <>
      <p className="text-sm text-text-2"><span className="font-medium text-text">{c.mine ? 'You' : c.author}</span>, {dateTime(c.created_at)}</p>
      <p className="break-words whitespace-pre-wrap">{c.body}</p>
    </>
  )
  return (
    <section aria-label="Comments" className="grid gap-4 border-t border-line pt-5">
      <h3 className="text-lg">Comments</h3>
      {first.length > 0 && (
        <ul className="grid gap-4">
          {first.map((c) => (
            <li key={c.id} className="grid gap-1">
              {said(c)}
              {c.at_s !== null && (c.version === item.version && open
                ? <button type="button" onClick={() => seek(c.at_s!)} className="tabular min-h-8 justify-self-start text-sm text-accent-text underline">Show the moment at {duration(Math.floor(c.at_s))}</button>
                : <p className="text-sm text-text-2">About an earlier version</p>)}
              {item.comments.filter((a) => a.parent_id === c.id).map((a) => (
                <div key={a.id} className="mt-1 border-l-2 border-line pl-3.5">{said(a)}</div>
              ))}
            </li>
          ))}
        </ul>
      )}
      {open && (
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            if (text.trim() && !send.isPending) portal.sure(() => send.mutate())
          }}
        >
          <TextArea label="Write a comment" rows={2} maxLength={2000} value={text} onFocus={pause} onChange={(e) => setText(e.target.value)} />
          <Checkbox checked={timed} onChange={(e) => setTimed(e.target.checked)} label={<>About the moment at <span className="tabular">{duration(Math.floor(now))}</span></>} />
          <FormError error={send.error} />
          <Button type="submit" className="justify-self-start" busy={send.isPending} disabled={!text.trim()}>Add comment</Button>
        </form>
      )}
    </section>
  )
}

function One({ item, portal, next, several }: { item: Item; portal: Portal; next: () => void; several: boolean }) {
  const video = useRef<HTMLVideoElement>(null)
  const [now, setNow] = useState(0)
  const askedAt = useRef(0)
  return (
    <article aria-label={item.title ?? 'Video'} className="grid items-start gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] md:gap-10">
      <div className={cx('mx-auto flex max-w-full items-center justify-center overflow-hidden rounded-panel bg-surface-2', SHAPE[item.format], item.format === 'landscape' ? 'w-full' : 'h-[70dvh] max-md:h-[58dvh]')}>
        {item.video_url ? (
          // The captions are part of the picture
          // oxlint-disable-next-line jsx-a11y/media-has-caption
          <video
            ref={video}
            src={item.video_url}
            poster={item.cover_url ?? undefined}
            aria-label={item.title ?? 'Video'}
            controls
            playsInline
            preload="metadata"
            className="size-full"
            onTimeUpdate={(e) => setNow(e.currentTarget.currentTime)}
            onSeeked={(e) => setNow(e.currentTarget.currentTime)}
            onError={() => {
              if (Date.now() - askedAt.current < 60_000) return
              askedAt.current = Date.now()
              portal.refresh() // the link to the video works for ten minutes
            }}
          />
        ) : (
          <p className="p-6 text-center text-text-2">This version is no longer shown.</p>
        )}
      </div>
      <div className="grid min-w-0 gap-5">
        <div>
          <h2 className="text-xl break-words">{item.title ?? 'Video'}</h2>
          <p className="tabular text-text-2">{several && `${item.client}, `}{duration(item.duration_s)}</p>
        </div>
        <Decision item={item} portal={portal} next={next} />
        {Object.keys(item.texts).length > 0 && <Texts copy={item.texts} />}
        <Comments
          item={item}
          portal={portal}
          now={now}
          pause={() => video.current?.pause()}
          seek={(t) => {
            if (!video.current) return
            video.current.currentTime = t
            video.current.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
          }}
        />
      </div>
    </article>
  )
}

/** One video at a time, the undecided ones first. */
export function Items({ page, portal }: { page: PortalPage; portal: Portal }) {
  const [order] = useState(() => page.items.map((i) => i.request_id)) // what was decided keeps its place
  const items = [...page.items].sort((a, b) => (order.indexOf(a.request_id) + 1 || 1000) - (order.indexOf(b.request_id) + 1 || 1000))
  const [at, setAt] = useState(items[0]?.request_id)
  const index = Math.max(0, items.findIndex((i) => i.request_id === at))
  const item = items[index]
  const waiting = items.filter((i) => i.status === 'pending')
  if (!item) return null
  const go = (to: Item | undefined) => {
    if (!to) return
    setAt(to.request_id)
    scrollTo({ top: 0 })
  }
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className={cx(waiting.length ? 'text-text-2' : 'font-medium text-success')}>
          {waiting.length ? `${items.length - waiting.length} of ${items.length} done` : 'Thank you. Nothing is waiting for you.'}
        </p>
        {items.length > 1 && (
          <nav aria-label="Videos" className="flex items-center gap-2">
            <Button icon={ArrowLeft} disabled={index === 0} onClick={() => go(items[index - 1])}>Previous</Button>
            <span className="tabular px-1 text-text-2">{index + 1} of {items.length}</span>
            <Button disabled={index === items.length - 1} onClick={() => go(items[index + 1])}>Next <ArrowRight size={16} aria-hidden /></Button>
          </nav>
        )}
      </div>
      <One
        key={item.request_id}
        item={item}
        portal={portal}
        several={new Set(items.map((i) => i.client)).size > 1}
        next={() => go(items.slice(index + 1).find((i) => i.status === 'pending') ?? waiting.find((i) => i !== item))}
      />
    </div>
  )
}
