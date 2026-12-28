import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { Building2, Clapperboard, Film, Search, Video, type LucideIcon } from 'lucide-react'
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { api, get } from '@/api/client'
import { clientsQuery } from '@/lib/data'
import { useWorkspace } from '@/lib/session'
import { cx } from '@/ui/cx'
import { useNav } from './nav'

type Found = { key: string; group: string; label: string; note?: string; icon: LucideIcon; go: () => void }

function useFound(text: string): { items: Found[]; busy: boolean; error: unknown } {
  const { id, slug, can } = useWorkspace()
  const navigate = useNavigate()
  const pages = useNav()
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [q, setQ] = useState('')
  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 180)
    return () => clearTimeout(t)
  }, [text])
  const search = useQuery({
    queryKey: ['org', id, 'search', q],
    enabled: q.length > 1 && can('sources.create', 'review.internal'),
    placeholderData: keepPreviousData,
    queryFn: async () => {
      const params = { params: { path: { org_id: id }, query: { q, limit: 5 } } }
      const [projects, videos, clips] = await Promise.all([
        get(api.GET('/api/v1/orgs/{org_id}/projects', params)),
        get(api.GET('/api/v1/orgs/{org_id}/sources', params)),
        get(api.GET('/api/v1/orgs/{org_id}/clips', params)),
      ])
      return { projects: projects.items, videos: videos.items, clips: clips.items }
    },
  })
  const typed = text.trim().toLowerCase()
  const has = (s: string) => s.toLowerCase().includes(typed)
  const clientOf = (client: string) => clients.find((c) => c.id === client)?.name
  const items: Found[] = pages.filter((p) => has(p.label)).map((p) => ({
    key: p.label, group: 'Go to', label: p.label, icon: p.icon, go: () => void navigate({ to: p.to, params: { slug } } as never),
  }))
  for (const c of clients.filter((x) => has(`${x.name} ${x.company ?? ''}`)).slice(0, typed ? 6 : 5))
    items.push({ key: c.id, group: 'Clients', label: c.name, note: c.company ?? undefined, icon: Building2, go: () => void navigate({ to: '/w/$slug/clients/$clientId', params: { slug, clientId: c.id } }) })
  if (typed.length > 1 && search.data) {
    for (const p of search.data.projects)
      items.push({ key: p.id, group: 'Projects', label: p.name, note: clientOf(p.client_id), icon: Clapperboard, go: () => void navigate({ to: '/w/$slug/projects/$projectId', params: { slug, projectId: p.id } }) })
    for (const c of search.data.clips)
      items.push({ key: c.id, group: 'Clips', label: c.title ?? 'Clip', note: clientOf(c.client_id), icon: Film, go: () => void navigate({ to: '/w/$slug/library', params: { slug }, search: { clip: c.id } }) })
    for (const v of search.data.videos)
      items.push({ key: v.id, group: 'Videos', label: v.title ?? v.file_name ?? 'Video', note: clientOf(v.client_id), icon: Video, go: () => void navigate({ to: '/w/$slug/projects/$projectId', params: { slug, projectId: v.project_id } }) })
  }
  return { items, busy: typed.length > 1 && (search.isFetching || q.toLowerCase() !== typed), error: search.error }
}

/** Search and go anywhere, with the keyboard alone. */
export function Palette({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [text, setText] = useState('')
  const [at, setAt] = useState(0)
  const { items, busy, error } = useFound(text)
  const list = useId()
  const index = Math.min(at, items.length - 1)
  useEffect(() => {
    const d = dialog.current!
    const before = document.activeElement
    d.showModal()
    return () => {
      d.close()
      if (before instanceof HTMLElement && before.isConnected) before.focus()
    }
  }, [])
  useEffect(() => {
    document.getElementById(`${list}-${index}`)?.scrollIntoView({ block: 'nearest' }) // newer browsers return a promise: no cleanup
  }, [index, list])

  function choose(item: Found | undefined) {
    if (!item) return
    onClose()
    item.go()
  }
  function onKeyDown(e: KeyboardEvent) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    if (step && items.length) setAt((index + step + items.length) % items.length)
    else if (e.key === 'Enter' && !e.nativeEvent.isComposing) choose(items[index])
    else return
    e.preventDefault()
  }
  return (
    // Clicking next to it closes it; the keyboard's way is Escape
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <dialog
      ref={dialog}
      aria-label="Search"
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => e.target === dialog.current && onClose()}
      className="animate-dialog mx-auto mt-[12dvh] w-[calc(100%-2rem)] max-w-xl overflow-hidden rounded-panel border border-line bg-surface-2 text-text shadow-float"
    >
      <div className="flex items-center gap-3 border-b border-line px-4">
        <Search size={18} className="shrink-0 text-text-3" aria-hidden />
        <input
          role="combobox"
          aria-expanded
          aria-controls={list}
          aria-activedescendant={items.length ? `${list}-${index}` : undefined}
          aria-label="Search clients, projects, videos and clips"
          placeholder="Search clients, projects, videos and clips"
          autoComplete="off"
          data-quiet-focus
          value={text}
          maxLength={100}
          onChange={(e) => {
            setText(e.target.value)
            setAt(0)
          }}
          onKeyDown={onKeyDown}
          className="h-13 w-full bg-transparent text-lg placeholder:text-text-3"
        />
      </div>
      <p role="status" className={items.length ? 'sr-only' : 'px-4 py-8 text-center text-text-2'}>
        {error ? 'The search did not work. Try again.' : busy ? 'Searching' : items.length ? `${items.length} found` : `Nothing matches “${text.trim()}”.`}
      </p>
      <div id={list} role="listbox" aria-label="Results" className={cx('max-h-[52dvh] overflow-y-auto', items.length > 0 && 'p-1.5')}>
        {[...new Set(items.map((i) => i.group))].map((group) => (
          <div key={group} role="group" aria-label={group}>
            <p aria-hidden className="px-2.5 pt-2.5 pb-1 text-xs text-text-3">{group}</p>
            {items.map((item, i) =>
              item.group !== group ? null : (
                // The keys are handled by the search field, which keeps the focus
                // oxlint-disable-next-line jsx-a11y/click-events-have-key-events
                <div
                  key={item.key}
                  id={`${list}-${i}`}
                  role="option"
                  tabIndex={-1}
                  aria-selected={i === index}
                  onPointerMove={() => i !== index && setAt(i)}
                  onClick={() => choose(item)}
                  className="flex h-10 cursor-pointer items-center gap-3 rounded-control px-2.5 aria-selected:bg-text/8 max-md:h-11"
                >
                  <item.icon size={16} className="shrink-0 text-text-3" aria-hidden />
                  <span className="truncate">{item.label}</span>
                  {item.note && <span className="ml-auto max-w-40 shrink-0 truncate text-sm text-text-2">{item.note}</span>}
                </div>
              ),
            )}
          </div>
        ))}
      </div>
    </dialog>
  )
}
