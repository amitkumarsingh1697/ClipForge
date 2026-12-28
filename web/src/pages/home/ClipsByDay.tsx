import { Link } from '@tanstack/react-router'
import { plural } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { cx } from '@/ui/cx'
import { Panel } from '@/ui/Page'

const show = (day: string, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-GB', { ...options, timeZone: 'UTC' }).format(new Date(`${day}T12:00:00Z`))

/** A round number at or above the highest column, that also halves to a whole number. */
export function top(most: number): number {
  for (let unit = 1; ; unit *= 10) for (const step of [2, 4, 10]) if (step * unit >= most) return step * unit
}

/** One column per day. Each column is a link to the clips of that day, which also makes it a list for screen readers. */
export function ClipsByDay({ days }: { days: { day: string; clips: number }[] }) {
  const { slug } = useWorkspace()
  const sum = (of: typeof days) => plural(of.reduce((n, d) => n + d.clips, 0), 'clip')
  const week = days.slice(-7) // a phone has no room for more columns that a finger can hit
  const early = (i: number) => i < days.length - 7 && 'max-sm:hidden'
  const max = top(Math.max(0, ...days.map((d) => d.clips)))
  return (
    <Panel title="Clips made" action={
      <span className="text-text-2">
        <span className="max-sm:hidden">{sum(days)} in {days.length} days</span>
        <span className="sm:hidden">{sum(week)} in {week.length} days</span>
      </span>
    }>
      <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3">
        <div aria-hidden className="tabular relative h-44 w-6 text-right text-xs text-text-3">
          {[max, max / 2, 0].map((n, i) => (
            <span key={n} className={cx('absolute right-0 -translate-y-1/2', ['top-0', 'top-1/2', 'top-full'][i])}>{n}</span>
          ))}
        </div>
        <div className="relative h-44">
          {['top-0', 'top-1/2', 'top-full'].map((at) => (
            <span key={at} aria-hidden className={cx('absolute inset-x-0 h-px bg-line', at)} />
          ))}
          <ul className="absolute inset-0 flex">
            {days.map((d, i) => (
              <li key={d.day} className={cx('h-full min-w-0 flex-1', early(i))}>
                <Link
                  to="/w/$slug/library"
                  params={{ slug }}
                  search={{ day: d.day }}
                  aria-label={`${show(d.day, { day: 'numeric', month: 'long' })}: ${plural(d.clips, 'clip')}`}
                  className="group relative flex h-full items-end justify-center rounded-[4px] hover:bg-text/4"
                >
                  {d.clips > 0 && <span className="w-3/5 max-w-6 min-w-1 rounded-t-[4px] bg-chart group-hover:brightness-115" style={{ height: `${(d.clips / max) * 100}%` }} />}
                  <span className={cx('pointer-events-none absolute top-1 z-10 hidden rounded-control border border-line bg-surface-3 px-2.5 py-1.5 whitespace-nowrap shadow-float group-hover:block group-focus-visible:block', i > days.length / 2 ? 'right-1/2' : 'left-1/2')}>
                    <span className="font-semibold">{plural(d.clips, 'clip')}</span>{' '}
                    <span className="text-text-2">{show(d.day, { weekday: 'short', day: 'numeric', month: 'short' })}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
        <span />
        <div aria-hidden className="flex pt-2 text-xs text-text-3">
          {days.map((d, i) => (
            <span key={d.day} className={cx('flex-1 text-center whitespace-nowrap', early(i))}>{(days.length - 1 - i) % 3 === 0 && <span className="-mx-4 inline-block">{show(d.day, { day: 'numeric', month: 'short' })}</span>}</span>
          ))}
        </div>
      </div>
    </Panel>
  )
}
