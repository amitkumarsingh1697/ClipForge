import { Link } from '@tanstack/react-router'
import { CircleAlert, Clock } from 'lucide-react'
import { date, daysLeft } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { cx } from '@/ui/cx'

/** A line above every page while the plan needs somebody. A trial is only mentioned in its last days. */
export function PlanNotice() {
  const { org, slug, can } = useWorkspace()
  const { plan_state: state, plan_until: until } = org
  const pays = can('billing.manage')
  if (state === 'ok' || (state === 'trial' && (!pays || !until || daysLeft(until) > 5)) || (state === 'past_due' && !pays)) return null
  const day = until && date(until, org.timezone)
  const words = {
    trial: `The free trial ends on ${day}.`,
    past_due: `The last payment did not go through. Please pay by ${day}, or the workspace is paused.`,
    paused: pays
      ? 'This workspace is paused. Nothing is deleted, but nothing can be added or changed.'
      : 'This workspace is paused: nothing can be added or changed. Ask its owner to choose a plan.',
  }[state]
  const Icon = state === 'trial' ? Clock : CircleAlert
  return (
    <div role="status" aria-label="Plan" className={cx('flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2.5 md:px-8', state === 'trial' ? 'border-line bg-surface-2' : 'border-danger/40 bg-danger/8')}>
      <Icon size={16} className={cx('shrink-0', state === 'trial' ? 'text-text-2' : 'text-danger')} aria-hidden />
      <span>{words}</span>
      {pays && (
        <Link to="/w/$slug/settings/billing" params={{ slug }} className="font-medium text-accent-text underline underline-offset-2">
          {state === 'past_due' ? 'Pay now' : 'Choose a plan'}
        </Link>
      )}
    </div>
  )
}
