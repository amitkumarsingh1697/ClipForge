import { useState } from 'react'
import { short, top } from '@/lib/analytics'
import { date, number, plural } from '@/lib/format'

export type Point = { at: string; views: number } // at: a day, or a moment

const when = (at: string, zone?: string) => (at.length === 10 ? date(`${at}T12:00:00Z`, 'UTC') : date(at, zone))

/** All views so far, over time. One series, so its title says what it is. The slider on top brings each day to the
 * pointer, the arrow keys and screen readers. */
export function ViewsChart({ points, label, zone, className = 'h-48' }: { points: Point[]; label: string; zone?: string; className?: string }) {
  const last = points.length - 1
  const [at, setAt] = useState<number | null>(null)
  if (points.length < 2) return null
  const max = top(Math.max(...points.map((p) => p.views)))
  const time = points.map((p) => Date.parse(p.at))
  const x = (i: number) => ((time[i]! - time[0]!) / (time[last]! - time[0]! || 1)) * 100
  const y = (i: number) => 100 - (points[i]!.views / max) * 100
  const line = points.map((_, i) => `${x(i)},${y(i)}`).join(' ')
  const shown = Math.min(at ?? last, last)
  const words = (i: number) => `${when(points[i]!.at, zone)}: ${plural(points[i]!.views, 'view')}`
  return (
    <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 pt-2">
      <div aria-hidden className={`tabular relative w-9 text-right text-xs text-text-3 ${className}`}>
        <span className="absolute right-0 top-0 -translate-y-1/2">{short(max)}</span>
        <span className="absolute right-0 top-1/2 -translate-y-1/2">{short(max / 2)}</span>
        <span className="absolute right-0 top-full -translate-y-1/2">0</span>
      </div>
      <div className={`relative ${className} rounded-[4px] has-focus-visible:outline-2 has-focus-visible:outline-offset-4 has-focus-visible:outline-accent-text`}>
        {['top-0', 'top-1/2', 'top-full'].map((t) => <span key={t} aria-hidden className={`absolute inset-x-0 h-px bg-line ${t}`} />)}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden className="absolute inset-0 size-full overflow-visible text-chart">
          <polygon points={`0,100 ${line} 100,100`} fill="currentColor" opacity="0.1" />
          <polyline points={line} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        </svg>
        {at !== null && <span aria-hidden className="absolute inset-y-0 w-px bg-line-strong" style={{ left: `${x(shown)}%` }} />}
        <span aria-hidden className="absolute size-2.5 -translate-1/2 rounded-full bg-chart ring-2 ring-surface-1" style={{ left: `${x(shown)}%`, top: `${y(shown)}%` }} />
        {at !== null && (
          <span aria-hidden className={`pointer-events-none absolute top-1 z-10 rounded-control border border-line bg-surface-3 px-2.5 py-1.5 whitespace-nowrap shadow-float ${x(shown) > 50 ? '-translate-x-full -ml-2' : 'ml-2'}`} style={{ left: `${x(shown)}%` }}>
            <span className="font-semibold">{number(points[shown]!.views)}</span> <span className="text-text-2">{when(points[shown]!.at, zone)}</span>
          </span>
        )}
        <input
          type="range" min={0} max={last} value={shown} aria-label={label} aria-valuetext={words(shown)}
          onChange={(e) => setAt(Number(e.target.value))}
          onFocus={(e) => e.target.matches(':focus-visible') && setAt(shown)}
          onBlur={() => setAt(null)}
          onPointerLeave={() => setAt(null)}
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect()
            const wanted = ((e.clientX - box.left) / box.width) * 100
            setAt(points.reduce((best, _, i) => (Math.abs(x(i) - wanted) < Math.abs(x(best) - wanted) ? i : best), 0))
          }}
          className="absolute inset-0 size-full cursor-crosshair opacity-0"
        />
      </div>
      <span />
      <div aria-hidden className="flex justify-between pt-2.5 text-xs text-text-3">
        <span>{when(points[0]!.at, zone)}</span>
        <span>{when(points[last]!.at, zone)}</span>
      </div>
    </div>
  )
}
