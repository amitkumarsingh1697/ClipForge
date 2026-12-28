// Apart from Button, because the client portal has no router
import { Link, type LinkProps } from '@tanstack/react-router'
import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { buttonClass, type Look } from './Button'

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
