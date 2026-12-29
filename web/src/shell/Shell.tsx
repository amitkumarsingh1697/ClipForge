import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, Outlet, useNavigate, useRouterState } from '@tanstack/react-router'
import { Bell as BellIcon, Check, ChevronsUpDown, CircleQuestionMark, Ellipsis, LogOut, PanelLeftClose, PanelLeftOpen, Plus, Search, UserRound } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { api, get } from '@/api/client'
import { jobsQuery, moving } from '@/lib/content'
import { MOD } from '@/lib/device'
import { initials } from '@/lib/format'
import { noticesQuery } from '@/lib/notices'
import { signedOut, useMe, useWorkspace, workspacesQuery } from '@/lib/session'
import { IconButton } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { Menu, MenuItem, MenuLabel, MenuLine } from '@/ui/Menu'
import { Avatar, Logo } from '@/ui/Status'
import { toast } from '@/ui/toast'
import { useNav, type NavItem } from './nav'
import { PlanNotice } from './PlanNotice'
import { UploadTray } from './UploadTray'

function WorkspaceSwitcher({ slim }: { slim?: boolean }) {
  const { org, slug } = useWorkspace()
  const all = useQuery(workspacesQuery).data ?? []
  const navigate = useNavigate()
  return (
    <Menu
      align="start"
      trigger={
        <button
          type="button"
          aria-label={`Workspace: ${org.name}. Change workspace`}
          className={cx('flex w-full items-center gap-2.5 rounded-control p-1.5 text-left transition-colors hover:bg-surface-2', slim && 'justify-center')}
        >
          <Avatar text={initials(org.name)} className="rounded-control!" />
          {!slim && (
            <>
              <span className="min-w-0 grow truncate font-semibold">{org.name}</span>
              <ChevronsUpDown size={16} className="shrink-0 text-text-3" aria-hidden />
            </>
          )}
        </button>
      }
    >
      <MenuLabel>Workspaces</MenuLabel>
      {all.map((o) => (
        <MenuItem key={o.id} onSelect={() => void navigate({ to: '/w/$slug', params: { slug: o.slug } })}>
          <Avatar text={initials(o.name)} className="size-6! rounded-[4px]! bg-surface-1!" />
          <span className="max-w-56 grow truncate">{o.name}</span>
          {o.slug === slug && <Check size={16} className="text-accent-text" aria-label="Open now" />}
        </MenuItem>
      ))}
      <MenuLine />
      <MenuItem icon={Plus} onSelect={() => void navigate({ to: '/welcome' })}>
        New workspace
      </MenuItem>
    </Menu>
  )
}

function UserMenu() {
  const me = useMe()
  const navigate = useNavigate()
  const signOut = useMutation({
    mutationFn: () => get(api.POST('/api/v1/auth/logout')),
    onSuccess: async () => {
      await navigate({ to: '/sign-in' })
      signedOut()
    },
    onError: toast.bad,
  })
  return (
    <Menu
      trigger={
        <button type="button" aria-label={`${me.name}: account menu`} className="rounded-full">
          <Avatar text={initials(me.name)} className="transition-colors hover:bg-line-strong/50" />
        </button>
      }
    >
      <div className="px-2.5 py-2">
        <p className="max-w-60 truncate font-medium">{me.name}</p>
        <p className="max-w-60 truncate text-sm text-text-3">{me.email}</p>
      </div>
      <MenuLine />
      <MenuItem icon={UserRound} onSelect={() => void navigate({ to: '/account' })}>
        Your account
      </MenuItem>
      <MenuItem icon={LogOut} onSelect={() => signOut.mutate()}>
        Sign out
      </MenuItem>
    </Menu>
  )
}

function SideLink({ item, slim }: { item: NavItem; slim: boolean }) {
  const { slug } = useWorkspace()
  return (
    <Link
      to={item.to}
      params={{ slug } as never}
      activeOptions={{ exact: item.exact ?? false }}
      title={slim ? item.label : undefined}
      aria-label={slim ? item.label : undefined}
      className={cx(
        'group relative flex h-9 items-center gap-3 rounded-control px-2.5 font-medium text-text-2 transition-colors duration-100',
        'hover:bg-surface-2 hover:text-text aria-[current=page]:bg-surface-3 aria-[current=page]:text-text',
        slim && 'justify-center px-0',
      )}
    >
      <span className="absolute inset-y-2 -left-3 w-0.75 rounded-r-full bg-accent-text opacity-0 group-aria-[current=page]:opacity-100" />
      <item.icon size={18} className="shrink-0 group-aria-[current=page]:text-accent-text" aria-hidden />
      {!slim && item.label}
    </Link>
  )
}

const SLIM = 'clipforge.sidebar'

function Sidebar() {
  const [slim, setSlim] = useState(() => localStorage.getItem(SLIM) === 'slim')
  const items = useNav()
  const toggle = () => {
    localStorage.setItem(SLIM, slim ? 'full' : 'slim')
    setSlim(!slim)
  }
  return (
    <aside className={cx('sticky top-0 flex h-dvh shrink-0 flex-col border-r border-line bg-surface-1 max-md:hidden', slim ? 'w-16' : 'w-60')}>
      <div className="flex h-14 items-center px-3">
        <WorkspaceSwitcher slim={slim} />
      </div>
      <nav aria-label="Main" className="grid grow content-start gap-0.5 overflow-y-auto px-3 py-2">
        {items.map((item) => (
          <SideLink key={item.label} item={item} slim={slim} />
        ))}
      </nav>
      <div className={cx('flex items-center border-t border-line p-3', slim ? 'justify-center' : 'justify-between')}>
        {!slim && (
          <span className="flex items-center gap-2 font-display font-bold text-text-2">
            <Logo size={20} /> ClipForge
          </span>
        )}
        <IconButton icon={slim ? PanelLeftOpen : PanelLeftClose} label={slim ? 'Show the sidebar' : 'Shrink the sidebar'} aria-expanded={!slim} onClick={toggle} />
      </div>
    </aside>
  )
}

/** Phones: up to four places at the bottom, and the rest under More. */
function BottomBar() {
  const { slug } = useWorkspace()
  const navigate = useNavigate()
  const items = useNav()
  const shown = items.filter((i) => i.phone).slice(0, 4)
  const more = items.filter((i) => !shown.includes(i))
  const look = 'flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-xs font-medium text-text-2 aria-[current=page]:text-accent-text'
  return (
    <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 flex border-t border-line bg-surface-1 pb-[env(safe-area-inset-bottom)] md:hidden">
      {shown.map((item) => (
        <Link key={item.label} to={item.to} params={{ slug } as never} activeOptions={{ exact: item.exact ?? false }} className={look}>
          <item.icon size={20} aria-hidden />
          {item.label}
        </Link>
      ))}
      {more.length > 0 && (
        <Menu
          side="top"
          trigger={
            <button type="button" className={look}>
              <Ellipsis size={20} aria-hidden /> More
            </button>
          }
        >
          {more.map((item) => (
            <MenuItem key={item.label} icon={item.icon} onSelect={() => void navigate({ to: item.to, params: { slug } } as never)}>
              {item.label}
            </MenuItem>
          ))}
        </Menu>
      )}
    </nav>
  )
}

// Loaded when they are first opened
const palette = () => import('./Palette').then((m) => ({ default: m.Palette }))
const Palette = lazy(palette)
const Tray = lazy(() => import('./Tray').then((m) => ({ default: m.Tray })))
const Help = lazy(() => import('./Help').then((m) => ({ default: m.Help })))
const SEEN = 'clipforge.seen'

function Bell({ onOpen }: { onOpen: () => void }) {
  const { id, can } = useWorkspace()
  const jobs = useQuery({ ...jobsQuery(id), enabled: can('sources.create') }).data ?? []
  const unread = useQuery(noticesQuery(id)).data?.unread ?? 0
  const [seen, setSeen] = useState(() => localStorage.getItem(SEEN) ?? '')
  const running = jobs.filter((j) => moving({ job: j })).length
  const failed = jobs.filter((j) => j.status === 'failed' && (j.finished_at ?? '') > seen).length
  const news = [unread && `${unread} new`, failed && `${failed} did not work`, running && `${running} in progress`].filter(Boolean).join(', ')
  return (
    <span className="relative">
      <IconButton
        icon={BellIcon}
        label={news ? `Notifications: ${news}` : 'Notifications'}
        onClick={() => {
          const now = new Date().toISOString()
          localStorage.setItem(SEEN, now)
          setSeen(now)
          onOpen()
        }}
      />
      {(unread > 0 || failed > 0 || running > 0) && (
        <span aria-hidden className={cx('tabular pointer-events-none absolute -top-0.5 -right-0.5 flex h-4.5 min-w-4.5 items-center justify-center rounded-full px-1 text-xs font-semibold text-canvas', failed ? 'bg-danger' : unread ? 'bg-accent-text' : 'bg-info')}>
          {failed + unread || running}
        </span>
      )}
    </span>
  )
}

function TopBar() {
  const [open, setOpen] = useState<'search' | 'tray' | 'help' | null>(null)
  const close = () => setOpen(null)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        // Not on top of a dialog that is open: its form would be left behind
        if (!document.querySelector('dialog[open]')) setOpen('search')
      }
    }
    addEventListener('keydown', onKey)
    // Fetched in a quiet moment, so that nothing typed right after the shortcut is lost
    const early = setTimeout(() => void palette().catch(() => {}), 1500)
    return () => {
      clearTimeout(early)
      removeEventListener('keydown', onKey)
    }
  }, [])
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-canvas/85 px-4 backdrop-blur-md md:px-8">
      <div className="min-w-0 md:hidden">
        <WorkspaceSwitcher />
      </div>
      <button type="button" onClick={() => setOpen('search')} className="flex h-9 w-full max-w-md items-center gap-2.5 rounded-control border border-line bg-surface-1 px-3 text-text-3 transition-colors hover:border-line-strong hover:text-text-2 max-md:hidden">
        <Search size={16} aria-hidden /> Search
        <span className="ml-auto text-xs">{MOD} K</span>
      </button>
      <div className="ml-auto flex items-center gap-1">
        <IconButton icon={Search} label="Search" className="md:hidden" onClick={() => setOpen('search')} />
        <Bell onOpen={() => setOpen('tray')} />
        <IconButton icon={CircleQuestionMark} label="Help" className="max-md:hidden" onClick={() => setOpen('help')} />
        <span className="ml-1.5 flex"><UserMenu /></span>
      </div>
      <Suspense>
        {open === 'search' && <Palette onClose={close} />}
        {open === 'tray' && <Tray onClose={close} />}
        {open === 'help' && <Help onClose={close} />}
      </Suspense>
    </header>
  )
}

/** After a change of page: start at the top, and tell screen readers where they are. */
function useNewPage() {
  const main = useRef<HTMLElement>(null)
  const path = useRouterState({ select: (s) => s.resolvedLocation?.pathname })
  const last = useRef(path)
  useEffect(() => {
    if (last.current && path && last.current !== path && !main.current?.contains(document.activeElement)) {
      main.current?.focus({ preventScroll: true })
    }
    last.current = path
  }, [path])
  return main
}

export function Shell() {
  const main = useNewPage()
  return (
    <div className="flex min-h-dvh">
      <a href="#main" className="sr-only z-70 rounded-control bg-accent px-3 py-2 text-white focus:not-sr-only focus:fixed! focus:top-2 focus:left-2">
        Skip to the content
      </a>
      <Sidebar />
      <div className="stage-light flex min-w-0 grow flex-col">
        <TopBar />
        <PlanNotice />
        <main id="main" ref={main} tabIndex={-1} className="grow max-md:pb-20">
          <Outlet />
        </main>
      </div>
      <BottomBar />
      <UploadTray />
    </div>
  )
}
