import { cx } from './cx'

/** `share` from 0 to 1. Without it, the length of the work is unknown, and only the words say that it goes on. */
export function Progress({ label, share, className }: { label: string; share?: number | null; className?: string }) {
  const percent = share == null ? undefined : Math.round(Math.min(Math.max(share, 0), 1) * 100)
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} className={cx('h-1.5 overflow-hidden rounded-full bg-surface-3', className)}>
      <div
        className={cx('h-full origin-left rounded-full bg-info transition-transform duration-220', percent === undefined && 'animate-wait opacity-60')}
        style={{ transform: `scaleX(${percent === undefined ? 1 : percent / 100})` }}
      />
    </div>
  )
}
