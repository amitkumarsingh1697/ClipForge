import { Link, type LinkProps } from '@tanstack/react-router'

export type Tab = { label: string; to: LinkProps['to']; exact?: boolean }

/** Tabs that are pages: each has its own address, so they can be linked to and the back button works. */
export function Tabs({ label, tabs }: { label: string; tabs: Tab[] }) {
  return (
    <nav aria-label={label} className="mb-6 flex gap-1 overflow-x-auto border-b border-line">
      {tabs.map((t) => (
        <Link
          key={t.label}
          to={t.to}
          params={true as never}
          activeOptions={{ exact: t.exact ?? false }}
          className="-mb-px border-b-2 border-transparent px-3 py-2.5 font-medium whitespace-nowrap text-text-2 transition-colors hover:text-text aria-[current=page]:border-accent-text aria-[current=page]:text-text focus-visible:outline-offset-[-2px]"
        >
          {t.label}
        </Link>
      ))}
    </nav>
  )
}
