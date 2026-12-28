import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearch } from '@tanstack/react-router'
import { ArrowLeft, ArrowRight, Columns2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { clipQuery, clipStatus, projectQuery, versionsQuery, type Clip } from '@/lib/content'
import { dateTime } from '@/lib/format'
import { approvalsQuery, commentsQuery } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { ClientName } from '@/pages/content/ClientName'
import { titleOf } from '@/pages/content/Clips'
import { Texts } from '@/pages/content/Texts'
import { Button, IconButton } from '@/ui/Button'
import { ButtonLink } from '@/ui/ButtonLink'
import { Select } from '@/ui/Field'
import { Loaded, Page, Panel, Trail } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { Comments } from './Comments'
import { Compare } from './Compare'
import { Decide, Record, useKeys } from './Decide'
import { Marks, Watch } from './Watch'

/** Going through what waits for a review, one clip after the other. */
function useQueue(clipId: string) {
  const { id, slug, can } = useWorkspace()
  const navigate = useNavigate()
  const waiting = useQuery({ ...approvalsQuery(id, { stage: 'internal' }), enabled: can('review.internal') }).data?.items ?? []
  const at = waiting.findIndex((w) => w.clip.id === clipId)
  const go = (to?: string) => void (to ? navigate({ to: '/w/$slug/clips/$clipId/review', params: { slug, clipId: to } }) : navigate({ to: '/w/$slug/approvals', params: { slug } }))
  const before = at > 0 ? waiting[at - 1]!.clip.id : undefined
  const after = at >= 0 ? waiting[at + 1]?.clip.id : undefined
  return {
    count: waiting.length,
    at,
    previous: before ? () => go(before) : undefined,
    next: after ? () => go(after) : undefined,
    // This one is decided, so the one after it follows, or the first one that was passed over
    decided: () => go(after ?? waiting.find((w) => w.clip.id !== clipId)?.clip.id),
  }
}

function Review({ clip }: { clip: Clip }) {
  const { id, slug, org, can } = useWorkspace()
  const search = useSearch({ from: '/inside/w/$slug/clips/$clipId/review' })
  const navigate = useNavigate({ from: '/w/$slug/clips/$clipId/review' })
  const project = useQuery(projectQuery(id, clip.project_id)).data
  const versions = useQuery({ ...versionsQuery(id, clip.id, clip.version), enabled: clip.version > 0 }).data ?? []
  const comments = useQuery(commentsQuery(id, clip.id)).data ?? []
  const video = useRef<HTMLVideoElement>(null)
  const [now, setNow] = useState(0)
  const [start, setStart] = useState(0) // where the next video begins that is loaded
  const queue = useQueue(clip.id)
  useKeys({ j: queue.next, k: queue.previous })

  const version = versions.some((v) => v.version === search.version) ? search.version! : clip.version
  const shown = versions.find((v) => v.version === version)
  const older = versions.filter((v) => v.version < version)
  const against = older.find((v) => v.version === search.compare)
  const open = (values: { version?: number; compare?: number }) => void navigate({ search: { ...search, ...values }, replace: true, resetScroll: false })
  const show = (to: number, at: number | null) => {
    if (to !== version || against) {
      setStart(at ?? 0)
      setNow(at ?? 0)
      open({ version: to === clip.version ? undefined : to, compare: undefined })
    } else if (at !== null && video.current) video.current.currentTime = at
    video.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }
  const status = clipStatus(clip)
  return (
    <Page
      wide
      title={titleOf(clip)}
      above={
        <Trail>
          <Link to="/w/$slug/approvals" params={{ slug }}>Approvals</Link>
          <span aria-hidden>/</span>
          {project && <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId: project.id }} search={{ clip: clip.id }}>{project.name}</Link>}
          {queue.at >= 0 && queue.count > 1 && (
            <span className="ml-auto flex items-center gap-1">
              <span className="tabular mr-1 text-sm">{queue.at + 1} of {queue.count} waiting</span>
              <IconButton icon={ArrowLeft} label="Previous clip" disabled={!queue.previous} onClick={queue.previous} aria-keyshortcuts="k" />
              <IconButton icon={ArrowRight} label="Next clip" disabled={!queue.next} onClick={queue.next} aria-keyshortcuts="j" />
            </span>
          )}
        </Trail>
      }
      about={<span className="flex flex-wrap items-center gap-x-4 gap-y-1"><ClientName clientId={clip.client_id} /><Status tone={status.tone}>{status.text}</Status></span>}
      actions={can('clips.edit') && clip.version > 0 && <ButtonLink to="/w/$slug/clips/$clipId/edit" params={{ slug, clipId: clip.id }}>Edit</ButtonLink>}
    >
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <section aria-label="The clip" className="grid min-w-0 gap-4 rounded-panel border border-line bg-surface-1 p-4 shadow-edge lg:sticky lg:top-18">
          {!clip.version ? (
            <p className="py-20 text-center text-text-2">The video appears here when it is ready.</p>
          ) : against && shown ? (
            <Compare key={`${against.version}-${version}`} clip={clip} older={against} newer={shown} />
          ) : (
            <>
              <Watch clip={clip} version={version} video={video} start={start} onTime={setNow} />
              {shown && <Marks comments={comments.filter((c) => c.version === version && !c.parent_id && !c.resolved_at)} length={shown.duration_s} now={now} seek={(t) => show(version, t)} />}
            </>
          )}
          {versions.length > 1 && (
            <div className="flex flex-wrap items-end gap-3">
              <div className="min-w-48 grow">
                <Select label="Version" value={version} onChange={(e) => show(Number(e.target.value), null)}>
                  {versions.map((v) => (
                    <option key={v.version} value={v.version}>Version {v.version}{v.version === clip.version ? ' (newest)' : ''}, {dateTime(v.created_at, org.timezone)}</option>
                  ))}
                </Select>
              </div>
              {against ? (
                <Button onClick={() => open({ compare: undefined })}>Stop comparing</Button>
              ) : (
                older.length > 0 && <Button icon={Columns2} onClick={() => open({ compare: older[0]!.version })}>Compare with version {older[0]!.version}</Button>
              )}
            </div>
          )}
        </section>
        <div className="grid min-w-0 gap-6">
          <Panel title="Review">
            <Decide clip={clip} next={queue.decided} />
          </Panel>
          {clip.version > 0 && (
            <Panel title="Comments">
              <Comments clip={clip} version={version} now={now} show={show} pause={() => video.current?.pause()} />
            </Panel>
          )}
          {shown && <Panel title="Texts for posts"><Texts key={version} copy={shown.copy} /></Panel>}
          <Panel title="History"><Record clip={clip} /></Panel>
        </div>
      </div>
    </Page>
  )
}

export function ReviewPage() {
  const { id } = useWorkspace()
  const { clipId } = useParams({ from: '/inside/w/$slug/clips/$clipId/review' })
  return <Loaded query={useQuery({ ...clipQuery(id, clipId), refetchOnMount: 'always' })}>{(clip) => <Review key={clip.id} clip={clip} />}</Loaded>
}
