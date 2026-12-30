import { useState } from 'react'
import { trimmed, type Draft, type Editing } from '@/lib/editing'
import { cx } from '@/ui/cx'

/** 72.34 -> 1:12.3 */
export const clock = (t: number) => {
  const tenths = Math.round(Math.max(0, t) * 10)
  return `${Math.floor(tenths / 600)}:${String(Math.floor(tenths / 10) % 60).padStart(2, '0')}.${tenths % 10}`
}

// Three of the browser's own sliders on top of each other, so arrow keys and screen readers work. A slider's knob stays
// inside its track, so each one is half a knob wider than the pictures on both sides (-mx-2)
const slider =
  'absolute inset-y-0 -left-2 w-[calc(100%+1rem)] appearance-none bg-transparent forced-color-adjust-none ' +
  '[&::-webkit-slider-runnable-track]:h-full [&::-moz-range-track]:h-full [&::-moz-range-track]:bg-transparent ' +
  '[&::-webkit-slider-thumb]:h-full [&::-webkit-slider-thumb]:w-4 [&::-webkit-slider-thumb]:appearance-none ' +
  '[&::-moz-range-thumb]:h-full [&::-moz-range-thumb]:w-4 [&::-moz-range-thumb]:border-0 '
const knob =
  'pointer-events-none focus-visible:outline-none [&::-webkit-slider-thumb]:pointer-events-auto [&::-moz-range-thumb]:pointer-events-auto ' +
  '[&::-webkit-slider-thumb]:cursor-ew-resize [&::-moz-range-thumb]:cursor-ew-resize [&::-webkit-slider-thumb]:rounded-[4px] [&::-moz-range-thumb]:rounded-[4px] ' +
  '[&::-webkit-slider-thumb]:bg-accent [&::-moz-range-thumb]:bg-accent ' +
  'focus-visible:[&::-webkit-slider-thumb]:bg-white focus-visible:[&::-moz-range-thumb]:bg-white'

export function Timeline({ copy, strip, draft, now, seek, change }: {
  copy: NonNullable<Editing['work_copy']>
  strip: string
  draft: Draft
  now: number
  seek: (t: number) => void
  change: (d: Draft) => void
}) {
  const [broken, setBroken] = useState(false)
  const { start_s: from, end_s: to } = copy
  const at = (t: number) => `${(Math.min(1, Math.max(0, (t - from) / (to - from)))) * 100}%`
  const same = { min: from, max: to, step: 0.1 }
  const trim = (side: 'start' | 'end', value: string) => {
    const next = trimmed(draft, side, Number(value), from, to)
    change(next)
    seek(side === 'start' ? next.start : Math.max(next.start, next.end - 0.1))
  }
  return (
    <div className="px-2">
      <div className="relative h-16 max-md:h-18">
        <div className="absolute inset-0 overflow-hidden rounded-[4px] bg-surface-2">
          {!broken && <img src={strip} alt="" onError={() => setBroken(true)} className="size-full object-fill" />}
          <div className="absolute inset-y-0 left-0 bg-black/70" style={{ width: at(draft.start) }} />
          <div className="absolute inset-y-0 right-0 bg-black/70" style={{ left: at(draft.end) }} />
          <div className="absolute inset-y-0 border-y-2 border-accent" style={{ left: at(draft.start), width: `calc(${at(draft.end)} - ${at(draft.start)})` }} />
          {draft.lines.map((l) => l.end_s > from && l.start_s < to && (
            <span key={l.start_s} className="absolute bottom-1 h-1 rounded-full bg-white/80" style={{ left: at(l.start_s), width: `max(2px, calc(${at(l.end_s)} - ${at(l.start_s)} - 1px))` }} />
          ))}
        </div>
        <input
          type="range"
          {...same}
          aria-label="Position"
          aria-valuetext={clock(now)}
          value={now}
          onChange={(e) => seek(Number(e.target.value))}
          className={cx(slider, 'cursor-pointer rounded-[4px] [&::-moz-range-thumb]:bg-transparent [&::-webkit-slider-thumb]:bg-transparent')}
        />
        <span aria-hidden className="pointer-events-none absolute -inset-y-1 w-0.5 -translate-x-1/2 bg-white shadow-[0_0_3px_#000]" style={{ left: at(now) }} />
        <input type="range" {...same} aria-label="Start of the clip" aria-valuetext={clock(draft.start)} value={draft.start} onChange={(e) => trim('start', e.target.value)} className={cx(slider, knob)} />
        <input type="range" {...same} aria-label="End of the clip" aria-valuetext={clock(draft.end)} value={draft.end} onChange={(e) => trim('end', e.target.value)} className={cx(slider, knob)} />
      </div>
      <div className="mt-1.5 flex justify-between text-sm text-text-3 tabular">
        <span>{clock(from)}</span>
        <span>{clock(to)}</span>
      </div>
    </div>
  )
}
