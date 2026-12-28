import { Check, ChevronDown, CircleAlert } from 'lucide-react'
import { useId, type ComponentProps, type ReactNode } from 'react'
import { ApiFailure } from '@/api/client'
import { cx } from './cx'

const control =
  'w-full rounded-control border border-line-strong bg-canvas px-3 text-text placeholder:text-text-3 ' +
  'aria-invalid:border-danger disabled:opacity-60 max-md:text-lg'

type Common = { label: string; hint?: ReactNode; error?: string; optional?: boolean }

function Frame({ id, label, hint, error, optional, children }: Common & { id: string; children: ReactNode }) {
  return (
    <div className="grid content-start gap-1.5">
      <label htmlFor={id} className="font-medium">
        {label} {optional && <span className="font-normal text-text-3">(optional)</span>}
      </label>
      {children}
      {hint && (
        <p id={`${id}-hint`} className="text-sm text-text-3">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="flex items-start gap-1.5 text-sm text-danger">
          <CircleAlert size={14} className="mt-0.75 shrink-0" aria-hidden /> {error}
        </p>
      )}
    </div>
  )
}

function useControl({ hint, error }: Common) {
  const id = useId()
  const describedBy = [error && `${id}-error`, hint && `${id}-hint`].filter(Boolean).join(' ') || undefined
  return { id, 'aria-invalid': error ? true : undefined, 'aria-describedby': describedBy }
}

export function TextField({ label, hint, error, optional, className, ...rest }: Common & ComponentProps<'input'>) {
  const a11y = useControl({ label, hint, error })
  return (
    <Frame {...{ label, hint, error, optional }} id={a11y.id}>
      <input {...a11y} {...rest} className={cx(control, 'h-10 max-md:h-11', className)} />
    </Frame>
  )
}

export function TextArea({ label, hint, error, optional, className, ...rest }: Common & ComponentProps<'textarea'>) {
  const a11y = useControl({ label, hint, error })
  return (
    <Frame {...{ label, hint, error, optional }} id={a11y.id}>
      <textarea rows={3} {...a11y} {...rest} className={cx(control, 'py-2', className)} />
    </Frame>
  )
}

/** The browser's own list: it works with every keyboard, phone and screen reader. */
export function Select({ label, hint, error, optional, className, children, ...rest }: Common & ComponentProps<'select'>) {
  const a11y = useControl({ label, hint, error })
  return (
    <Frame {...{ label, hint, error, optional }} id={a11y.id}>
      <div className="relative">
        <select {...a11y} {...rest} className={cx(control, 'h-10 appearance-none pr-9 max-md:h-11', className)}>
          {children}
        </select>
        <ChevronDown size={16} className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-text-3" aria-hidden />
      </div>
    </Frame>
  )
}

export function Checkbox({ label, hint, className, ...rest }: { label: ReactNode; hint?: ReactNode } & Omit<ComponentProps<'input'>, 'type'>) {
  const id = useId()
  return (
    <div className={cx('flex items-start gap-3', className)}>
      <span className="relative mt-0.5 flex size-4.5 shrink-0">
        <input
          id={id}
          type="checkbox"
          aria-describedby={hint ? `${id}-hint` : undefined}
          {...rest}
          className="peer size-4.5 appearance-none rounded-[4px] border border-line-strong bg-canvas checked:border-accent checked:bg-accent disabled:opacity-50"
        />
        <Check size={14} strokeWidth={3} className="pointer-events-none absolute inset-0.5 text-white opacity-0 peer-checked:opacity-100" aria-hidden />
      </span>
      <div>
        <label htmlFor={id}>{label}</label>
        {hint && (
          <p id={`${id}-hint`} className="text-sm text-text-3">
            {hint}
          </p>
        )}
      </div>
    </div>
  )
}

/** What went wrong with a form. Problems that belong to one of the `shown` fields are written there instead. */
export function FormError({ error, shown = [] }: { error: unknown; shown?: string[] }) {
  if (!error) return null
  const named = error instanceof ApiFailure ? Object.keys(error.fields) : []
  if (named.length && named.every((f) => shown.includes(f))) return null
  return (
    <p role="alert" className="flex items-start gap-2 rounded-control border border-danger/40 bg-danger/8 px-3 py-2 text-danger">
      <CircleAlert size={16} className="mt-0.75 shrink-0" aria-hidden />
      {error instanceof Error ? error.message : 'Something went wrong. Please try again.'}
    </p>
  )
}

export function fieldError(error: unknown, field: string): string | undefined {
  if (!(error instanceof ApiFailure)) return
  const text = error.fields[field]
  if (!text) return
  // The API's own sentences start with a capital. The rest are short notes for programs, so its message is better
  return /^[A-Z].*\.$/.test(text) || error.code === 'invalid' ? text.replace(/^Value error, /, '') : error.message
}

export const values = (form: HTMLFormElement) => Object.fromEntries(new FormData(form)) as Record<string, string>
