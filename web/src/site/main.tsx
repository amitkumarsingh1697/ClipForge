// The pages that anybody can read. They have no router: each address is a page of its own.
import { QueryClientProvider, useQuery } from '@tanstack/react-query'
import { StrictMode, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { api, get, type Schemas } from '@/api/client'
import { queryClient } from '@/lib/query'
import { buttonClass } from '@/ui/Button'
import { Loaded } from '@/ui/Page'
import { Logo } from '@/ui/Status'
import { Landing } from './Landing'
import { Privacy } from './Privacy'
import { Terms } from './Terms'
import '../styles.css'

export type Site = Schemas['Site']

function Frame({ site, children }: { site: Site; children: ReactNode }) {
  return (
    <div className="stage-light flex min-h-dvh flex-col">
      <a href="#main" className="sr-only z-70 rounded-control bg-accent px-3 py-2 text-white focus:not-sr-only focus:fixed! focus:top-2 focus:left-2">
        Skip to the content
      </a>
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between gap-4 px-4 py-4 md:px-8">
        <a href="/" className="flex items-center gap-2.5 font-display text-lg font-bold">
          <Logo /> ClipForge
        </a>
        <nav aria-label="Account" className="flex gap-2">
          <a href="/sign-in" className={buttonClass('ghost')}>Sign in</a>
          {site.open && <a href="/register" className={buttonClass('primary', 'max-sm:hidden')}>Create an account</a>}
        </nav>
      </header>
      <main id="main" tabIndex={-1} className="grow">{children}</main>
      <footer className="border-t border-line">
        <div className="mx-auto flex w-full max-w-6xl flex-wrap items-start justify-between gap-x-10 gap-y-4 px-4 py-8 text-text-2 md:px-8">
          <div>
            <p>{site.seller || 'ClipForge'}</p>
            {site.address && <p className="text-sm whitespace-pre-line text-text-3">{site.address}</p>}
          </div>
          <nav aria-label="About" className="flex flex-wrap gap-x-6 gap-y-2 [&_a:hover]:text-text [&_a:hover]:underline">
            <a href="/terms">Terms</a>
            <a href="/privacy">Privacy</a>
            {site.email && <a href={`mailto:${site.email}`}>{site.email}</a>}
          </nav>
        </div>
      </footer>
    </div>
  )
}

function Here() {
  const site = useQuery({ queryKey: ['site'], queryFn: () => get(api.GET('/api/v1/site')) })
  return (
    <Loaded query={site}>
      {(s) => <Frame site={s}>{location.pathname.startsWith('/privacy') ? <Privacy site={s} /> : location.pathname.startsWith('/terms') ? <Terms site={s} /> : <Landing site={s} />}</Frame>}
    </Loaded>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <Here />
    </QueryClientProvider>
  </StrictMode>,
)
