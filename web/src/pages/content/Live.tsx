import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useParams } from '@tanstack/react-router'
import { Radio, RotateCcw, Scissors, Square, Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { api, get } from '@/api/client'
import { contentChanged, FORMATS } from '@/lib/content'
import { duration, plural } from '@/lib/format'
import { facts, liveQuery, liveStatus, type Live, type Moment } from '@/lib/live'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { FormError, TextField } from '@/ui/Field'
import { Empty, Loaded, Page, Panel, Trail } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'
import { useJob } from './jobs'

const SHOWN_S = 600

/** How loud the last ten minutes were, with the moments that were saved. The list below says the same in words. */
function Loudness({ state }: { state: NonNullable<Live['state']> }) {
  const last = state.levels.at(-1)?.[0]
  if (last === undefined) return <p className="py-8 text-center text-text-3">The sound level appears with the first seconds of the stream.</p>
  const from = last - SHOWN_S
  const top = Math.max(0.02, ...state.levels.map(([, v = 0]) => v))
  const bars = state.levels.map(([t = 0, v = 0]) => {
    const h = Math.max(1, (v / top) * 80)
    return `M${(t - from).toFixed(1)} ${50 - h / 2}v${h.toFixed(1)}`
  })
  const marks = state.events.filter((e) => e.at >= from && (e.kind === 'moment' || e.kind === 'mark'))
  return (
    <svg viewBox={`0 0 ${SHOWN_S} 100`} preserveAspectRatio="none" className="h-28 w-full" role="img" aria-label={`Sound level of the last ten minutes, with ${plural(marks.length, 'saved moment')}`}>
      {state.gaps.filter((g) => g.at + g.s >= from).map((g) => (
        <rect key={g.at} x={g.at - from} width={Math.max(2, g.s)} height="100" className="fill-warning/20" />
      ))}
      <path d={bars.join('')} className="stroke-accent-text" strokeWidth="0.8" />
      {marks.map((e) => (
        <path key={`${e.at}${e.kind}`} d={`M${e.at - from} 0v100`} className="stroke-success" strokeWidth="1.5" />
      ))}
    </svg>
  )
}

function MomentCard({ moment: m, streamId, projectId }: { moment: Moment; streamId: string; projectId: string }) {
  const { id, slug, can } = useWorkspace()
  const video = useRef<HTMLVideoElement>(null)
  const [url, setUrl] = useState(m.video_url) // a new link would restart the player, so it is taken only when the old one ends
  const [part, setPart] = useState({ start_s: String(m.start_s), end_s: String(m.end_s) })
  const path = { org_id: id, moment_id: m.id }
  const after = () => {
    void queryClient.invalidateQueries({ queryKey: liveQuery(id, streamId).queryKey })
    void contentChanged(id)
  }
  const make = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/moments/{moment_id}/clips', { params: { path }, body: { start_s: Number(part.start_s), end_s: Number(part.end_s) } })),
    onSuccess: () => {
      toast.ok('The clip is being made.')
      after()
    },
  })
  const drop = useMutation({
    mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/moments/{moment_id}', { params: { path } })),
    onSuccess: after,
    onError: toast.bad,
  })
  const name = `${m.title ?? 'Moment'} at ${duration(m.at_s)}`
  const here = (which: keyof typeof part) => setPart((p) => ({ ...p, [which]: (video.current?.currentTime ?? 0).toFixed(1) }))
  const field = (which: keyof typeof part, label: string) => (
    <div className="flex items-end gap-1.5">
      <div className="grow">
        <TextField label={label} type="number" inputMode="decimal" min={0} max={m.length_s} step={0.1} required value={part[which]} onChange={(e) => setPart((p) => ({ ...p, [which]: e.target.value }))} />
      </div>
      <Button aria-label={`${label}: Here, where the video is now`} onClick={() => here(which)} className="max-md:h-11 h-10">Here</Button>
    </div>
  )
  return (
    <li className="flex flex-col overflow-hidden rounded-panel border border-line bg-surface-1 shadow-edge">
      {url ? (
        // The words of a stream are not known before a clip of it is made
        // oxlint-disable-next-line jsx-a11y/media-has-caption
        <video ref={video} src={`${url}#t=${m.start_s}`} controls playsInline preload="metadata" aria-label={name} className="aspect-video w-full bg-black" onError={() => m.video_url !== url && setUrl(m.video_url)} />
      ) : (
        <p className="p-4 text-text-3">The video of this moment was deleted to save space.</p>
      )}
      <div className="grid gap-3 p-4">
        <div>
          <h3 className="font-medium">{name}</h3>
          <p className="text-sm text-text-2">{m.reason}</p>
          {m.said && <p className="mt-1 line-clamp-3 text-sm text-text-2">“{m.said}”</p>}
        </div>
        {url && can('sources.create') && (
          <form
            className="grid gap-3"
            onSubmit={(e) => {
              e.preventDefault()
              make.mutate()
            }}
          >
            <div className="grid grid-cols-2 gap-3">
              {field('start_s', 'Start (s)')}
              {field('end_s', 'End (s)')}
            </div>
            <FormError error={make.error} />
            <div className="flex flex-wrap gap-2">
              <Button type="submit" look="primary" icon={Scissors} busy={make.isPending}>Make the clip</Button>
              {m.state === 'waiting' && (
                <Button look="ghost" icon={Trash2} busy={drop.isPending} onClick={() => drop.mutate()}>Drop</Button>
              )}
            </div>
          </form>
        )}
        {m.clips.length > 0 && (
          <ul className="grid gap-1 border-t border-line pt-3 text-sm">
            {m.clips.map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-2">
                <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId }} search={{ clip: c.id }} className="tabular text-accent-text hover:underline">
                  {duration(c.start_s)} to {duration(c.end_s)}, {FORMATS[c.format]}
                </Link>
                <Status tone={c.render_status === 'ready' ? 'good' : c.render_status === 'failed' ? 'bad' : 'busy'}>
                  {c.render_status === 'ready' ? 'Ready' : c.render_status === 'failed' ? 'Failed' : 'Being made'}
                </Status>
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  )
}

const Times = ({ empty, items }: { empty: string; items: { at: number; text: string; bad?: boolean }[] }) =>
  items.length ? (
    // The newest is on top. A scrolling list has to be reachable with the keyboard
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <ol tabIndex={0} className="max-h-72 overflow-y-auto px-5 py-3">
      {items.toReversed().map((e, i) => (
        <li key={`${e.at}${items.length - i}`} className="grid grid-cols-[4rem_1fr] gap-2 py-1">
          <span className="tabular text-text-3">{duration(Math.max(0, e.at))}</span>
          <span className={cx('break-words', e.bad && 'text-warning')}>{e.text}</span>
        </li>
      ))}
    </ol>
  ) : (
    <p className="p-5 text-text-3">{empty}</p>
  )

function Studio({ live }: { live: Live }) {
  const { source, state, moments } = live
  const waiting = moments.filter((m) => m.state === 'waiting').length
  const active = source.job?.status === 'running' || source.job?.status === 'queued'
  return (
    <div className="grid gap-6">
      {source.error && !active && <p role="alert" className="max-w-3xl text-danger">{source.error}</p>}
      {state && (
        <Panel title="The stream">
          <dl className="mb-4 flex flex-wrap gap-x-8 gap-y-3">
            {facts(live).map((f) => (
              <div key={f.label}>
                <dt className="text-sm text-text-3">{f.label}</dt>
                <dd className={cx('tabular font-medium', f.bad && 'text-warning')}>{f.value}</dd>
              </div>
            ))}
          </dl>
          <Loudness state={state} />
        </Panel>
      )}
      <section>
        <h2 className="mb-1 text-lg">Moments</h2>
        <p className="mb-4 text-text-2" role="status">
          {waiting ? `${plural(waiting, 'moment waits', 'moments wait')} for you. Watch, set the start and the end, then make the clip.` : moments.length ? 'Nothing waits for you.' : active ? 'None yet. They appear here as soon as something happens.' : 'No moments were saved.'}
        </p>
        {moments.length > 0 && (
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,19rem),1fr))] gap-4">
            {moments.map((m) => (
              <MomentCard key={m.id} moment={m} streamId={source.id} projectId={source.project_id} />
            ))}
          </ul>
        )}
      </section>
      {state && (
        <div className="grid gap-6 lg:grid-cols-2">
          <Panel flush title="What happened">
            <Times empty="Nothing yet." items={state.events.map((e) => ({ ...e, text: e.kind === 'moment' ? `Moment: ${e.text}` : e.text, bad: e.kind === 'lost' || e.kind === 'problem' }))} />
          </Panel>
          <Panel flush title="What was said">
            {state.transcript?.error && <p className="px-5 pt-4 text-warning">Speech recognition: {state.transcript.error}</p>}
            {!!state.transcript?.left_out && <p className="px-5 pt-4 text-text-3">{plural(state.transcript.left_out, 'piece was', 'pieces were')} left out, because the server is busy.</p>}
            <Times empty={live.live_transcript ? 'Nothing yet.' : 'Off for this stream. Switch it on when you start one.'} items={state.lines} />
          </Panel>
        </div>
      )}
      {!state && active && <Empty icon={Radio} title="Connecting to the stream">This takes a few seconds. After that you see here what happens in it.</Empty>}
    </div>
  )
}

export function LivePage() {
  const { id, slug, can } = useWorkspace()
  const { projectId, sourceId } = useParams({ from: '/inside/w/$slug/projects/$projectId/live/$sourceId' })
  const live = useQuery(liveQuery(id, sourceId))
  const { stop, retry } = useJob()
  const again = () => void queryClient.invalidateQueries({ queryKey: liveQuery(id, sourceId).queryKey })
  const mark = useMutation({
    mutationFn: () => get(api.POST('/api/v1/orgs/{org_id}/live/{source_id}/mark', { params: { path: { org_id: id, source_id: sourceId } } })),
    onSuccess: () => toast.ok('Marked. It appears below in a few seconds.'),
    onError: toast.bad,
  })
  return (
    <Loaded query={live}>
      {(l) => {
        const job = l.source.job
        const status = liveStatus(l)
        return (
          <Page
            title={l.source.title || 'Live stream'}
            about={
              <span className="flex flex-wrap items-center gap-x-3">
                <Status tone={status.tone}>{status.text}</Status>
                <a href={l.url} target="_blank" rel="noopener noreferrer" className="max-w-full truncate underline hover:text-text">{l.url}</a>
              </span>
            }
            actions={
              can('sources.create') && job && (
                <>
                  {job.status === 'running' && !l.stopping && (
                    <Button look="primary" icon={Scissors} busy={mark.isPending} disabled={l.state?.state !== 'watching'} onClick={() => mark.mutate()}>Clip this now</Button>
                  )}
                  {(job.status === 'running' || job.status === 'queued') && (
                    <Button icon={Square} busy={stop.isPending || l.stopping} onClick={() => stop.mutate(job.id, { onSuccess: again })}>Stop watching</Button>
                  )}
                  {(job.status === 'failed' || job.status === 'cancelled') && (
                    <Button look="primary" icon={RotateCcw} busy={retry.isPending} onClick={() => retry.mutate(job.id, { onSuccess: again })}>Go on watching</Button>
                  )}
                </>
              )
            }
            above={
              <Trail>
                <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId }}>Back to the project</Link>
              </Trail>
            }
          >
            <Studio live={l} />
          </Page>
        )
      }}
    </Loaded>
  )
}
