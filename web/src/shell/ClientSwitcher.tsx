import { useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { Check, ChevronsUpDown } from 'lucide-react'
import { clientQuery, clientsQuery } from '@/lib/data'
import { initials } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Menu, MenuItem, MenuLabel } from '@/ui/Menu'
import { Avatar } from '@/ui/Status'

/** On every page that belongs to one client: posting for the wrong client is the worst mistake an agency can make. */
export function ClientSwitcher({ clientId }: { clientId: string }) {
  const { id, slug } = useWorkspace()
  const navigate = useNavigate()
  const client = useQuery(clientQuery(id, clientId)).data
  const all = useQuery(clientsQuery(id)).data ?? []
  if (!client) return null
  return (
    <Menu
      align="start"
      trigger={
        <button type="button" aria-label={`Client: ${client.name}. Change client`} className="-ml-1 flex max-w-72 items-center gap-2 rounded-control border border-line bg-surface-2 py-1 pr-2 pl-1 font-medium text-text transition-colors hover:bg-surface-3 max-md:min-h-11">
          <Avatar text={initials(client.name)} className="size-6! rounded-[4px]! text-[0.625rem]!" />
          <span className="truncate">{client.name}</span>
          <ChevronsUpDown size={14} className="shrink-0 text-text-3" aria-hidden />
        </button>
      }
    >
      <MenuLabel>Clients</MenuLabel>
      <div className="max-h-80 overflow-y-auto">
        {all.map((c) => (
          <MenuItem key={c.id} onSelect={() => void navigate({ to: '/w/$slug/clients/$clientId', params: { slug, clientId: c.id } })}>
            <Avatar text={initials(c.name)} className="size-6! rounded-[4px]! bg-surface-1! text-[0.625rem]!" />
            <span className="max-w-56 grow truncate">{c.name}</span>
            {c.id === clientId && <Check size={16} className="text-accent-text" aria-label="Open now" />}
          </MenuItem>
        ))}
      </div>
    </Menu>
  )
}
