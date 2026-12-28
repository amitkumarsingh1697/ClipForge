import { Check, CircleAlert, CircleDashed, LoaderCircle, Minus } from 'lucide-react'
import type { Schemas } from '@/api/client'
import { cx } from '@/ui/cx'

type Step = Schemas['Step']
const LOOKS = {
  pending: [CircleDashed, 'text-text-3', 'Not started'],
  active: [LoaderCircle, 'text-info', 'Now'],
  done: [Check, 'text-success', 'Done'],
  skipped: [Minus, 'text-text-3', 'Skipped'],
  failed: [CircleAlert, 'text-danger', 'Failed'],
  warn: [CircleAlert, 'text-warning', 'Done, with a remark'],
} as const

/**
 * How far the job is, from 0 to 1, counted in finished steps as the engine reports them, and the part of the step it is
 * on when that is known. Not a guess of the time: steps take different times.
 */
export function overall(steps: Step[]): number | null {
  if (!steps.length) return null
  const done = steps.filter((s) => s.state === 'done' || s.state === 'skipped' || s.state === 'warn').length
  const now = steps.find((s) => s.state === 'active')?.pct ?? 0
  return Math.min((done + now / 100) / steps.length, 1)
}

/** What the engine really did and is doing, in its own words. */
export function Steps({ steps }: { steps: Step[] }) {
  return (
    <ol className="grid gap-2">
      {steps.map((s) => {
        const [Icon, color, word] = LOOKS[s.state]
        return (
          <li key={s.key} className="flex items-start gap-2.5">
            <Icon size={16} className={cx('mt-0.75 shrink-0', color, s.state === 'active' && 'animate-spin')} aria-label={word} />
            <span className={cx('min-w-0', s.state === 'pending' && 'text-text-3')}>
              {s.label}
              {s.state === 'active' && s.pct != null && <span className="tabular text-text-2">, {Math.round(s.pct)}%</span>}
              {s.detail && <span className="block text-sm break-words text-text-3">{s.detail}</span>}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
