import { useState, type PointerEvent, type RefObject } from 'react'
import { Checkbox } from '@/ui/Field'
import { cropWidth, placeAt, type Draft, type Editing } from '@/lib/editing'

/** About what TikTok, Reels and Shorts cover with their own buttons and texts on a phone. */
const Covered = () => (
  <div aria-hidden className="pointer-events-none absolute inset-0 [&>div]:absolute [&>div]:bg-danger/35">
    <div className="inset-x-0 top-0 h-[8%]" />
    <div className="inset-x-0 bottom-0 h-[20%]" />
    <div className="right-0 bottom-[20%] h-[35%] w-[14%]" />
  </div>
)

/**
 * The original with the part that the clip shows. The texts only show what is said when: the finished video has them
 * in the look of the brand.
 */
export function Stage({ editing: e, draft, video, src, now, onTime, onPlaying, onCrop, onBroken }: {
  editing: Editing
  draft: Draft
  video: RefObject<HTMLVideoElement | null>
  src: string
  now: number
  onTime: (t: number) => void
  onPlaying: (playing: boolean) => void
  onCrop: (crop: number) => void
  onBroken: () => void
}) {
  const [grab, setGrab] = useState<{ x: number; crop: number; at: number } | null>(null)
  const [apps, setApps] = useState(false)
  const share = cropWidth(e)
  const crop = grab ? grab.at : placeAt(e, draft, now)
  const left = share ? crop * (1 - share) : 0
  const inside = now >= draft.start && now < draft.end
  const line = inside && draft.effects.captions && draft.effects.caption_style !== 'none' ? draft.lines.find((l) => now >= l.start_s && now < l.end_s)?.text : null
  const hook = inside && now < draft.start + 3 ? draft.hook.trim() : ''

  const move = (ev: PointerEvent<HTMLDivElement>) => {
    if (!grab || !share) return
    const width = ev.currentTarget.parentElement!.clientWidth
    const at = Math.round(Math.min(1, Math.max(0, grab.crop + (ev.clientX - grab.x) / (width * (1 - share)))) * 1000) / 1000
    setGrab({ ...grab, at })
    onCrop(at)
  }
  return (
    <>
    <div className="relative mx-auto max-h-[56dvh] max-w-full overflow-hidden rounded-control bg-black" style={{ aspectRatio: `${e.source.width ?? 16} / ${e.source.height ?? 9}` }}>
      {/* The captions are drawn over it */}
      {/* oxlint-disable-next-line jsx-a11y/media-has-caption */}
      <video
        ref={video}
        src={src}
        aria-label="The original video"
        playsInline
        preload="auto"
        className="size-full"
        onLoadedMetadata={(ev) => void (ev.currentTarget.currentTime = now - e.work_copy!.start_s)}
        onTimeUpdate={(ev) => onTime(ev.currentTarget.currentTime)}
        onSeeked={(ev) => onTime(ev.currentTarget.currentTime)}
        onPlay={() => onPlaying(true)}
        onPause={() => onPlaying(false)}
        onError={onBroken}
      />
      {share && (
        <>
          <div className="pointer-events-none absolute inset-y-0 left-0 bg-black/65" style={{ width: `${left * 100}%` }} />
          <div className="pointer-events-none absolute inset-y-0 right-0 bg-black/65" style={{ width: `${(1 - left - share) * 100}%` }} />
        </>
      )}
      <div
        className={`@container absolute inset-y-0 ${share ? 'cursor-grab touch-none outline-2 -outline-offset-2 outline-white/85 active:cursor-grabbing' : 'pointer-events-none'}`}
        style={{ left: `${left * 100}%`, width: `${(share ?? 1) * 100}%` }}
        // The slider under "Picture" does the same with the keyboard
        onPointerDown={(ev) => {
          ev.currentTarget.setPointerCapture(ev.pointerId)
          setGrab({ x: ev.clientX, crop, at: crop })
        }}
        onPointerMove={move}
        onPointerUp={() => setGrab(null)}
        onPointerCancel={() => setGrab(null)}
      >
        {apps && <Covered />}
        {hook && <p className="absolute inset-x-[6%] top-[12%] text-center text-[7cqw] leading-tight font-bold"><span className="box-decoration-clone bg-white px-[2cqw] text-black">{hook}</span></p>}
        {line && <p className="absolute inset-x-[5%] bottom-[24%] text-center text-[7cqw] leading-tight font-bold text-white [text-shadow:0_0_4px_#000,0_0_4px_#000,0_1px_8px_#000]">{line}</p>}
      </div>
    </div>
      {e.format === 'vertical' && <Checkbox label="Show what the apps cover with their buttons" checked={apps} onChange={(ev) => setApps(ev.target.checked)} />}
    </>
  )
}
