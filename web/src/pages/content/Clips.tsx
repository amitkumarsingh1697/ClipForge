import { Film, Square, SquareCheck } from 'lucide-react'
import { memo } from 'react'
import { Link } from '@tanstack/react-router'
import { clipStatus, FORMATS, type Clip } from '@/lib/content'
import { ago, duration } from '@/lib/format'
import { cx } from '@/ui/cx'
import { Progress } from '@/ui/Progress'
import { Status } from '@/ui/Status'
import { ClientName } from './ClientName'
import { overall } from './Steps'

export const titleOf = (c: Clip) => c.title || 'Clip without a title'
/** Before the clip is finished there is only a raw loudness value, which says nothing to people. */
export const scoreOf = (c: Clip) => (c.version > 0 && c.score !== null ? Math.round(c.score) : null)

type Picking = { picked?: boolean; onPick?: (id: string) => void }

/** Opens the clip on top of the page it is on, with its own address. */
const ToClip = ({ clip, className, children }: { clip: Clip; className?: string; children: React.ReactNode }) => (
  <Link to="." search={((s: Record<string, unknown>) => ({ ...s, clip: clip.id })) as never} resetScroll={false} className={className}>
    {children}
  </Link>
)

function Pick({ clip, picked, onPick, className }: { clip: Clip; className?: string } & Picking) {
  if (!onPick) return null
  const Icon = picked ? SquareCheck : Square
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={picked}
      aria-label={`Select ${titleOf(clip)}`}
      onClick={() => onPick(clip.id)}
      className={cx('flex size-8 items-center justify-center rounded-control max-md:size-11', picked ? 'text-accent-text' : 'text-text-2 hover:text-text', className)}
    >
      <Icon size={18} aria-hidden />
    </button>
  )
}

const Picture = ({ clip, className }: { clip: Clip; className?: string }) =>
  clip.cover_url ? (
    <img src={clip.cover_url} alt="" loading="lazy" decoding="async" className={cx('object-contain', className)} />
  ) : (
    <Film size={24} className="text-text-3" aria-hidden />
  )

export const ClipCard = memo(function ClipCard({ clip, showClient, picked, onPick }: { clip: Clip; showClient?: boolean } & Picking) {
  const status = clipStatus(clip)
  const score = scoreOf(clip)
  const busy = clip.job?.status === 'running'
  return (
    <li className={cx('group relative flex flex-col overflow-hidden rounded-panel border bg-surface-1 shadow-edge transition-colors', picked ? 'border-accent-text' : 'border-line hover:border-line-strong')}>
      <ToClip clip={clip} className="flex grow flex-col focus-visible:outline-offset-[-2px]">
        <span className="relative flex aspect-[9/14] items-center justify-center bg-canvas">
          <Picture clip={clip} className="size-full" />
          <span className="tabular absolute right-2 bottom-2 rounded-[4px] bg-black/75 px-1.5 py-0.5 text-xs font-medium">{duration(clip.duration_s)}</span>
          <span className="absolute bottom-2 left-2 rounded-[4px] bg-black/75 px-1.5 py-0.5 text-xs font-medium">{FORMATS[clip.format].split(' ')[1]}</span>
        </span>
        <span className="grid grow content-between gap-2 border-t border-line p-3">
          <span className="line-clamp-2 min-h-11 font-medium break-words">{titleOf(clip)}</span>
          <span className="grid gap-1.5 text-sm">
            {showClient && <span className="flex text-text-2"><ClientName clientId={clip.client_id} /></span>}
            <span className="flex items-center justify-between gap-2">
              <Status tone={status.tone}>{status.text}</Status>
              {score !== null && <span className="tabular text-text-2" title="How strong the moment is, from 0 to 100">Score {score}</span>}
            </span>
            {busy && <Progress label={`Progress of ${titleOf(clip)}`} share={overall(clip.progress)} />}
          </span>
        </span>
      </ToClip>
      <Pick clip={clip} picked={picked} onPick={onPick} className="absolute top-1.5 left-1.5 bg-black/70" />
    </li>
  )
})

export const ClipRow = memo(function ClipRow({ clip, showClient, picked, onPick }: { clip: Clip; showClient?: boolean } & Picking) {
  const status = clipStatus(clip)
  const score = scoreOf(clip)
  return (
    <li className="flex items-center gap-2 pr-5 pl-3 transition-colors hover:bg-surface-2">
      <Pick clip={clip} picked={picked} onPick={onPick} />
      <ToClip clip={clip} className="grid min-w-0 grow grid-cols-[2.5rem_minmax(0,1fr)_auto] items-center gap-x-4 py-2 md:grid-cols-[2.5rem_minmax(0,1fr)_9rem_4rem_4rem_5rem_7rem]">
        <span className="flex h-14 w-10 items-center justify-center overflow-hidden rounded-[4px] bg-canvas">
          <Picture clip={clip} className="size-full" />
        </span>
        <span className="min-w-0">
          <span className="block truncate font-medium">{titleOf(clip)}</span>
          {showClient && <span className="flex text-sm text-text-3"><ClientName clientId={clip.client_id} /></span>}
        </span>
        <Status tone={status.tone}>{status.text}</Status>
        <span className="tabular text-sm text-text-2 max-md:hidden">{duration(clip.duration_s)}</span>
        <span className="text-sm text-text-2 max-md:hidden">{FORMATS[clip.format].split(' ')[1]}</span>
        <span className="tabular text-sm text-text-2 max-md:hidden">{score !== null && `Score ${score}`}</span>
        <span className="text-sm text-text-3 max-md:hidden">{ago(clip.created_at)}</span>
      </ToClip>
    </li>
  )
})

export const ClipGrid = ({ children }: { children: React.ReactNode }) => (
  <ul className="grid grid-cols-[repeat(auto-fill,minmax(10.5rem,1fr))] gap-4">{children}</ul>
)
