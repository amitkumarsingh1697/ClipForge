import { FilePen } from 'lucide-react'
import type { ReactNode } from 'react'
import { date } from '@/lib/format'
import { useTitle } from '@/lib/title'
import type { Site } from './main'

export function Text({ title, site, children }: { title: string; site: Site; children: ReactNode }) {
  useTitle(title)
  return (
    <article className="mx-auto w-full max-w-3xl px-4 py-8 text-lg md:px-8 [&_a]:text-accent-text [&_a]:underline [&_li]:mt-1.5 [&_p]:mt-3 [&_ul]:mt-3 [&_ul]:list-disc [&_ul]:pl-5">
      <h1 className="text-3xl">{title}</h1>
      {site.terms_version ? (
        <p className="text-text-3">Valid from {date(`${site.terms_version}T12:00:00Z`, 'UTC')}</p>
      ) : (
        <div className="mt-5 flex gap-3 rounded-panel border border-warning/40 bg-warning/6 px-5 py-4 text-base">
          <FilePen size={18} className="mt-0.5 shrink-0 text-warning" aria-hidden />
          <span><strong className="font-medium">This is a draft.</strong> A lawyer has not checked it yet, and it binds nobody. It says how ClipForge works today.</span>
        </div>
      )}
      {children}
    </article>
  )
}

export function Part({ title, id, children }: { title: string; id?: string; children: ReactNode }) {
  return (
    <section id={id} className="mt-9 scroll-mt-6 text-text-2">
      <h2 className="text-xl text-text">{title}</h2>
      {children}
    </section>
  )
}

export const Contact = ({ site }: { site: Site }) =>
  site.email ? <a href={`mailto:${site.email}`}>{site.email}</a> : <span>the address that will be named here</span>
