import { Link, type LinkProps } from '@tanstack/react-router'
import { LoaderCircle, type LucideIcon } from 'lucide-react'
import type { ComponentProps, ReactNode } from 'react'
import { cx } from './cx'

type Look = 'primary' | 'secondary' | 'ghost' | 'danger'
const LOOKS: Record<Look, string> = {
  primary: 'bg-accent text-white hover:bg-accent-hover shadow-edge',
  secondary: 'border border-line bg-surface-2 text-text hover:bg-surface-3 shadow-edge',
  ghost: 'text-text-2 hover:bg-surface-2 hover:text-text',
  danger: 'border border-danger/40 text-danger hover:bg-danger/10',
}
export const buttonClass = (look: Look = 'secondary', className?: string) =>
  cx(
    'inline-flex h-9 max-md:h-11 shrink-0 items-center justify-center gap-2 rounded-control px-3.5 font-medium',
    'whitespace-nowrap transition-colors duration-100 disabled:opacity-50',
    LOOKS[look],
    className,
  )

type Props = ComponentProps<'button'> & { look?: Look; icon?: LucideIcon; busy?: boolean; children: ReactNode }

/** While `busy` it keeps its name and focus, and can't be pressed twice. */
export function Button({ look, icon: Icon, busy, className, children, type = 'button', onClick, ...rest }: Props) {
  return (
    <button
      {...rest}
      type={busy ? 'button' : type}
      aria-disabled={busy || undefined}
      aria-busy={busy || undefined}
      onClick={busy ? undefined : onClick}
      className={buttonClass(look, className)}
    >
      {busy ? <LoaderCircle size={16} className="animate-spin" aria-hidden /> : Icon && <Icon size={16} aria-hidden />}
      {children}
    </button>
  )
}

export function ButtonLink({ look, icon: Icon, className, children, ...to }: LinkProps & {
  look?: Look
  icon?: LucideIcon
  className?: string
  children: ReactNode
}) {
  return (
    <Link {...to} className={buttonClass(look, className)}>
      {Icon && <Icon size={16} aria-hidden />}
      {children}
    </Link>
  )
}

export function IconButton({ icon: Icon, label, className, ...rest }: ComponentProps<'button'> & { icon: LucideIcon; label: string }) {
  return (
    <button
      type="button"
      {...rest}
      aria-label={label}
      title={label}
      className={cx(
        'inline-flex size-9 max-md:size-11 shrink-0 items-center justify-center rounded-control text-text-2',
        'transition-colors duration-100 hover:bg-surface-2 hover:text-text disabled:opacity-50',
        className,
      )}
    >
      <Icon size={18} aria-hidden />
    </button>
  )
}
