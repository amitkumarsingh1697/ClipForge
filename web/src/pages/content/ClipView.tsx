import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { Copy, Download, History, Pencil, RotateCcw, Square, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { clipQuery, clipStatus, FORMATS, media, mediaQuery, projectQuery, versionsQuery, type Clip } from '@/lib/content'
import { dateTime, duration, size } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Button, ButtonLink, IconButton } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Confirm, Dialog } from '@/ui/Dialog'
import { Select } from '@/ui/Field'
import { Failure, Skeleton } from '@/ui/Page'
import { Progress } from '@/ui/Progress'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'
import { Assign } from './Assign'
import { ClientName } from './ClientName'
import { scoreOf, titleOf } from './Clips'
import { useDeleteClips, useJob, useRestore } from './jobs'
import { overall, Steps } from './Steps'

const SHAPE = { vertical: 'aspect-9/16', portrait: 'aspect-4/5', square: 'aspect-square', landscape: 'aspect-video' }

function Player({ clip, version }: { clip: Clip; version: number }) {
  const { id } = useWorkspace()
  const file = useQuery({ ...mediaQuery(id, clip.id, version), enabled: version > 0 })
  const box = cx('mx-auto flex max-h-[68dvh] max-w-full items-center justify-center overflow-hidden rounded-control bg-canvas', SHAPE[clip.format], clip.format === 'landscape' ? 'w-full' : 'h-[68dvh]')
  if (!version) return <div className={cx(box, 'px-6 text-center text-text-3')}>The video appears here when it is ready.</div>
  if (file.error) return <Failure error={file.error} retry={() => void file.refetch()} />
  return (
    <div className={box}>
      {file.data && (
        // The captions are part of the picture
        // oxlint-disable-next-line jsx-a11y/media-has-caption
        <video key={version} src={file.data.video_url} poster={file.data.cover_url ?? undefined} aria-label={titleOf(clip)} controls playsInline preload="metadata" className="size-full" />
      )}
    </div>
  )
}

const TEXTS = { instagram: 'Instagram', tiktok: 'TikTok', facebook: 'Facebook', youtube_description: 'YouTube description' } as const

function Texts({ copy }: { copy: Record<string, unknown> }) {
  const found = (Object.keys(TEXTS) as (keyof typeof TEXTS)[]).filter((k) => typeof copy[k] === 'string' && copy[k])
  const [key, setKey] = useState(found[0])
  if (!key) return null
  const text = String(copy[key])
  return (
    <section className="grid gap-2">
      <div className="flex items-end gap-2">
        <div className="grow">
          <Select label="Text for" value={key} onChange={(e) => setKey(e.target.value as keyof typeof TEXTS)}>
            {found.map((k) => (
              <option key={k} value={k}>{TEXTS[k]}</option>
            ))}
          </Select>
        </div>
        <IconButton icon={Copy} label="Copy this text" className="h-10!" onClick={() => void navigator.clipboard.writeText(text).then(() => toast.ok('Copied.'), () => toast.bad('The browser did not allow copying.'))} />
      </div>
      {/* It scrolls, so the keyboard has to reach it */}
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div tabIndex={0} role="group" aria-label={`Text for ${TEXTS[key]}`} className="max-h-44 overflow-y-auto rounded-control border border-line bg-canvas p-3 break-words whitespace-pre-wrap text-text-2">
        {text}
      </div>
    </section>
  )
}

function Details({ clip, onClose }: { clip: Clip; onClose: () => void }) {
  const { id, slug, org, can } = useWorkspace()
  const versions = useQuery({ ...versionsQuery(id, clip.id, clip.version), enabled: clip.version > 0 }).data ?? []
  const project = useQuery(projectQuery(id, clip.project_id)).data
  const [picked, setPicked] = useState<number | null>(null)
  const [asking, setAsking] = useState(false)
  const [fetching, setFetching] = useState(false)
  const { stop, retry } = useJob()
  const remove = useDeleteClips(onClose)
  const restore = useRestore(clip, () => setPicked(null))
  const version = picked ?? clip.version
  const shown = versions.find((v) => v.version === version)
  const status = clipStatus(clip)
  const score = scoreOf(clip)
  const job = clip.job
  const active = job?.status === 'queued' || job?.status === 'running'

  async function download() {
    setFetching(true)
    try {
      // The link makes the browser save the file, so this page stays
      window.location.assign((await media(id, clip.id, version, true)).video_url)
    } catch (e) {
      toast.bad(e)
    } finally {
      setFetching(false)
    }
  }
  return (
    <div className="grid items-start gap-6 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <Player clip={clip} version={version} />
      <div className="grid gap-5">
        <div className="grid gap-2">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-text-2">
            <ClientName clientId={clip.client_id} />
            {project && <Link to="/w/$slug/projects/$projectId" params={{ slug, projectId: project.id }} className="underline hover:text-text">{project.name}</Link>}
          </div>
          <Status tone={status.tone}>{status.text}</Status>
          {clip.error && !active && <p className="text-danger">{clip.error}</p>}
          {job?.status === 'running' && <Progress label="Progress of this clip" share={overall(clip.progress)} />}
        </div>
        {(active || job?.status === 'failed' || job?.status === 'cancelled') && (
          <div className="grid gap-4 rounded-control border border-line bg-canvas p-4">
            {clip.progress.length > 0 && <Steps steps={clip.progress} />}
            {can('sources.create') &&
              (active ? (
                <Button icon={Square} busy={stop.isPending || job.cancel_requested} onClick={() => stop.mutate(job.id)} className="justify-self-start">Stop</Button>
              ) : (
                <Button icon={RotateCcw} busy={retry.isPending} onClick={() => retry.mutate(job!.id)} className="justify-self-start">Try again</Button>
              ))}
          </div>
        )}
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-5 gap-y-1.5 [&_dt]:text-text-3">
          <dt>Shape</dt>
          <dd>{FORMATS[clip.format]}{shown && <span className="tabular text-text-3">, {shown.width}×{shown.height}</span>}</dd>
          <dt>Length</dt>
          <dd className="tabular">{duration(shown?.duration_s ?? clip.duration_s)}</dd>
          <dt>From the video</dt>
          <dd className="tabular">{duration(clip.start_s)} to {duration(clip.end_s)}</dd>
          {score !== null && (
            <>
              <dt>Score</dt>
              <dd><span className="tabular">{score}</span> <span className="text-text-3">of 100</span></dd>
            </>
          )}
          {shown && (
            <>
              <dt>Made</dt>
              <dd>{dateTime(shown.created_at, org.timezone)}, {size(shown.bytes)}</dd>
            </>
          )}
        </dl>
        <Assign clip={clip} />
        {versions.length > 1 && (
          <Select label="Version" value={version} onChange={(e) => setPicked(Number(e.target.value))}>
            {versions.map((v) => (
              <option key={v.version} value={v.version}>
                Version {v.version}{v.version === clip.version ? ' (newest)' : ''}, {dateTime(v.created_at, org.timezone)}
              </option>
            ))}
          </Select>
        )}
        {can('clips.edit') && !active && version > 0 && (version !== clip.version || clip.render_status === 'failed') && (
          <div className="grid gap-2 justify-self-start">
            <Button icon={History} busy={restore.isPending} onClick={() => restore.mutate(version)}>Go back to version {version}</Button>
            <p className="text-sm text-text-3">It becomes the newest version. The others stay.</p>
          </div>
        )}
        {shown && <Texts key={version} copy={shown.copy} />}
        <div className="flex flex-wrap gap-2">
          {can('clips.edit') && !active && clip.version > 0 && (
            <ButtonLink look="primary" icon={Pencil} to="/w/$slug/clips/$clipId/edit" params={{ slug, clipId: clip.id }}>Edit</ButtonLink>
          )}
          <Button icon={Download} disabled={!version} busy={fetching} onClick={() => void download()}>
            Download
          </Button>
          {can('clips.edit') && (
            <Button look="danger" icon={Trash2} disabled={job?.status === 'running'} onClick={() => setAsking(true)}>
              Delete
            </Button>
          )}
        </div>
      </div>
      {asking && (
        <Confirm title="Delete this clip?" action="Delete" busy={remove.isPending} error={remove.error} onConfirm={() => remove.mutate([clip.id])} onClose={() => setAsking(false)}>
          All versions of “{titleOf(clip)}” are deleted. This can't be undone.
        </Confirm>
      )}
    </div>
  )
}

export function ClipView({ clipId, onClose }: { clipId: string; onClose: () => void }) {
  const { id } = useWorkspace()
  const clip = useQuery(clipQuery(id, clipId))
  return (
    <Dialog wide="xl" title={clip.data ? titleOf(clip.data) : 'Clip'} onClose={onClose}>
      {clip.data ? <Details clip={clip.data} onClose={onClose} /> : clip.error ? <Failure error={clip.error} retry={() => void clip.refetch()} /> : <Skeleton rows={5} />}
    </Dialog>
  )
}
