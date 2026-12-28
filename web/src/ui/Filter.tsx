import { ChevronDown } from 'lucide-react'
import type { ReactNode } from 'react'
import { cx } from './cx'

/** A small select in a row above a list. The first option is "all". */
export function Filter({ label, value, onChange, children }: { label: string; value: string; onChange: (value: string) => void; children: ReactNode }) {
  return (
    <div className="relative max-w-56">
      <select
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={cx('h-9 w-full appearance-none truncate rounded-control border border-line bg-surface-2 pr-8 pl-3 max-md:h-11', value ? 'text-text' : 'text-text-2')}
      >
        {children}
      </select>
      <ChevronDown size={14} className="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 text-text-3" aria-hidden />
    </div>
  )
}

/** Two or three ways to look at the same thing. */
export function Choice<T extends string>({ label, value, options, onChange }: {
  label: string
  value: T
  options: { value: T; label: ReactNode; name?: string }[]
  onChange: (value: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="flex rounded-control border border-line bg-surface-1 p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={o.value === value}
          aria-label={o.name}
          title={o.name}
          onClick={() => onChange(o.value)}
          className="flex h-7.5 items-center gap-1.5 rounded-[5px] px-3 font-medium text-text-2 transition-colors hover:text-text aria-pressed:bg-surface-3 aria-pressed:text-text max-md:h-10"
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}
