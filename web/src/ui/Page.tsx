import { CircleAlert, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { ApiFailure } from '@/api/client'
import { useTitle } from '@/lib/title'
import { Button } from './Button'
import { cx } from './cx'

/** The title, what can be done here, and the content of a page inside the shell. */
export function Page({ title, about, actions, above, children, wide }: {
  title: string
  about?: ReactNode
  actions?: ReactNode
  above?: ReactNode
  children: ReactNode
  wide?: boolean
}) {
  useTitle(title)
  return (
    <div className={cx('animate-page mx-auto w-full px-4 py-6 md:px-8 md:py-8', wide ? 'max-w-[1440px]' : 'max-w-6xl')}>
      {above}
      <header className="mb-6 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="text-2xl break-words">{title}</h1>
          {about && <div className="mt-1 text-text-2">{about}</div>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </header>
      {children}
    </div>
  )
}

/** A path back: where this page belongs. */
export function Trail({ children }: { children: ReactNode }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-3 flex min-h-8 flex-wrap items-center gap-x-1.5 text-text-2 [&_a:hover]:text-text [&_a:hover]:underline">
      {children}
    </nav>
  )
}

export function Panel({ title, action, children, className, flush }: {
  title?: ReactNode
  action?: ReactNode
  children: ReactNode
  className?: string
  flush?: boolean // the content reaches the edges, for lists and tables
}) {
  return (
    <section className={cx('min-w-0 rounded-panel border border-line bg-surface-1 shadow-edge', className)}>
      {title && (
        <header className="flex min-h-13 items-center justify-between gap-3 border-b border-line px-5 py-2">
          <h2 className="text-lg">{title}</h2>
          {action}
        </header>
      )}
      <div className={flush ? '' : 'p-5'}>{children}</div>
    </section>
  )
}

export function Empty({ icon: Icon, title, children, action }: { icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-14 text-center">
      {/* Three frames of a film, one of them cut out */}
      <div className="mb-5 flex items-end gap-1.5" aria-hidden>
        <span className="h-14 w-9 rounded-[5px] border border-line bg-surface-2" />
        <span className="flex h-16 w-11 -translate-y-1.5 items-center justify-center rounded-[6px] border border-line-strong bg-surface-3 text-text-2 shadow-float">
          <Icon size={18} />
        </span>
        <span className="h-14 w-9 rounded-[5px] border border-line bg-surface-2" />
      </div>
      <h2 className="text-lg">{title}</h2>
      {children && <p className="mt-1 max-w-md text-text-2">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  const known = error instanceof ApiFailure ? error : null
  return (
    <div role="alert" className="flex flex-col items-center px-6 py-14 text-center">
      <CircleAlert size={28} className="mb-3 text-danger" aria-hidden />
      <p className="font-medium">{known?.message ?? 'Something went wrong on this page.'}</p>
      {known?.requestId && known.status >= 500 && <p className="mt-1 text-sm text-text-3">Reference: {known.requestId}</p>}
      {retry && known?.status !== 404 && known?.status !== 403 && (
        <Button className="mt-4" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  )
}

export function Skeleton({ rows = 4, className = 'h-12' }: { rows?: number; className?: string }) {
  return (
    <div role="status" aria-label="Loading" className="animate-wait grid gap-2 p-5">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className={cx('rounded-control bg-surface-2', className)} />
      ))}
    </div>
  )
}

/** Loading, failed or there. */
export function Loaded<T>({ query, rows, children }: {
  query: { data: T | undefined; error: unknown; refetch: () => unknown }
  rows?: number
  children: (data: T) => ReactNode
}) {
  if (query.data !== undefined) return children(query.data)
  if (query.error) return <Failure error={query.error} retry={() => void query.refetch()} />
  return <Skeleton rows={rows} />
}
