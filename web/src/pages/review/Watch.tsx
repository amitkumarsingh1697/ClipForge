import { useQuery } from '@tanstack/react-query'
import { type RefObject } from 'react'
import { mediaQuery, type Clip } from '@/lib/content'
import { duration } from '@/lib/format'
import type { Comment } from '@/lib/review'
import { useWorkspace } from '@/lib/session'
import { titleOf } from '@/pages/content/Clips'
import { SHAPE } from '@/pages/content/shape'
import { cx } from '@/ui/cx'
import { Failure } from '@/ui/Page'

/** One version of a clip. `small` leaves room for a second one next to it. */
export function Watch({ clip, version, video, start = 0, small, muted, onTime, label }: {
  clip: Clip
  version: number
  video: RefObject<HTMLVideoElement | null>
  start?: number
  small?: boolean
  muted?: boolean
  onTime?: (t: number) => void
  label?: string
}) {
  const { id } = useWorkspace()
  const file = useQuery(mediaQuery(id, clip.id, version))
  if (file.error) return <Failure error={file.error} retry={() => void file.refetch()} />
  return (
    <div className={cx('mx-auto flex max-w-full items-center justify-center overflow-hidden rounded-control bg-canvas', SHAPE[clip.format], small || clip.format === 'landscape' ? 'max-h-[60dvh] w-full' : 'h-[62dvh]')}>
      {file.data && (
        // The captions are part of the picture
        // oxlint-disable-next-line jsx-a11y/media-has-caption
        <video
          key={version}
          ref={video}
          src={file.data.video_url}
          poster={start ? undefined : (file.data.cover_url ?? undefined)}
          aria-label={label ?? titleOf(clip)}
          controls={!small}
          muted={muted}
          playsInline
          preload="metadata"
          className="size-full"
          onLoadedMetadata={(e) => start && (e.currentTarget.currentTime = start)}
          onTimeUpdate={(e) => onTime?.(e.currentTarget.currentTime)}
          onSeeked={(e) => onTime?.(e.currentTarget.currentTime)}
        />
      )}
    </div>
  )
}

/** Where in the video the open comments are. The list of comments says the same, so the dots are left out for screen readers. */
export function Marks({ comments, length, now, seek }: { comments: Comment[]; length: number; now: number; seek: (t: number) => void }) {
  const timed = comments.filter((c) => c.at_s !== null)
  if (!timed.length) return null
  const at = (t: number) => `${Math.min(100, (t / length) * 100)}%`
  return (
    <div aria-hidden className="relative mx-3 h-7">
      <span className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-surface-3" />
      <span className="absolute left-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-text-3" style={{ width: at(now) }} />
      {timed.map((c) => (
        <button
          key={c.id}
          type="button"
          tabIndex={-1}
          aria-label={`Go to ${duration(Math.floor(c.at_s!))}`}
          title={`${duration(Math.floor(c.at_s!))} ${c.author}: ${c.body}`}
          onClick={() => seek(c.at_s!)}
          className="absolute top-1/2 flex size-7 -translate-1/2 items-center justify-center after:size-3 after:rounded-full after:border-2 after:border-surface-1 after:bg-accent-text hover:after:size-4"
          style={{ left: at(c.at_s!) }}
        />
      ))}
    </div>
  )
}
