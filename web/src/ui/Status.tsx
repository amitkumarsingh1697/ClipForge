import { Ban, Check, CircleAlert, CircleDashed, LoaderCircle, type LucideIcon } from 'lucide-react'
import { cx } from './cx'

type Tone = 'wait' | 'busy' | 'good' | 'warn' | 'bad' | 'off'
const TONES: Record<Tone, [LucideIcon, string]> = {
  wait: [CircleDashed, 'text-text-2'],
  busy: [LoaderCircle, 'text-info'],
  good: [Check, 'text-success'],
  warn: [CircleAlert, 'text-warning'],
  bad: [CircleAlert, 'text-danger'],
  off: [Ban, 'text-text-3'],
}

/** Always an icon and a word: colour alone says nothing to some people. */
export function Status({ tone, children, className }: { tone: Tone; children: string; className?: string }) {
  const [Icon, color] = TONES[tone]
  return (
    <span className={cx('inline-flex items-center gap-1.5 text-sm font-medium whitespace-nowrap', color, className)}>
      <Icon size={14} className={cx('shrink-0', tone === 'busy' && 'animate-spin')} aria-hidden />
      {children}
    </span>
  )
}

/** The letters are drawn by the style sheet, so that nothing reads them out next to the full name. */
export function Avatar({ text, className }: { text: string; className?: string }) {
  return (
    <span aria-hidden data-letters={text} className={cx('inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-surface-3 text-xs font-semibold text-text-2 before:content-[attr(data-letters)]', className)} />
  )
}

export function Logo({ size = 28 }: { size?: number }) {
  return <img src="/favicon.svg" alt="" width={size} height={size} />
}
