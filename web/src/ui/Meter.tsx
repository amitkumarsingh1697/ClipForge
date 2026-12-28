import { cx } from './cx'

/** How much of a limit is used. It turns yellow at 80% and red when nothing is left, and says so in words. With `goal`,
 * reaching the end is good news. */
export function Meter({ label, used, limit, unit, goal }: { label: string; used: number; limit: number | null; unit: string; goal?: boolean }) {
  const share = limit ? Math.min(used / limit, 1) : 0
  const full = !goal && limit !== null && used >= limit
  const near = !goal && !full && share >= 0.8
  const show = (n: number) => new Intl.NumberFormat('en', { maximumFractionDigits: 1 }).format(n)
  return (
    <div className="grid gap-2">
      <div className="flex items-baseline justify-between gap-3">
        <span className="font-medium">{label}</span>
        <span className="tabular text-sm text-text-2">
          {show(used)} {limit === null ? unit : `of ${show(limit)} ${unit}`}
          {full && <span className="text-danger">, limit reached</span>}
          {near && <span className="text-warning">, almost used up</span>}
        </span>
      </div>
      {limit !== null && (
        <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={limit} aria-valuenow={Math.min(used, limit)} className="h-1.5 overflow-hidden rounded-full bg-surface-3">
          <div className={cx('h-full origin-left rounded-full transition-transform duration-220', full ? 'bg-danger' : near ? 'bg-warning' : goal ? 'bg-chart' : 'bg-text-2')} style={{ transform: `scaleX(${share})` }} />
        </div>
      )}
    </div>
  )
}
