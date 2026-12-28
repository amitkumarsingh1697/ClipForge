import { useQuery } from '@tanstack/react-query'
import { clientQuery, clientsQuery } from '@/lib/data'
import { initials } from '@/lib/format'
import { useWorkspace } from '@/lib/session'
import { Avatar } from '@/ui/Status'

/** For lists that mix clients. */
export function ClientName({ clientId }: { clientId: string }) {
  const { id } = useWorkspace()
  const all = useQuery(clientsQuery(id)).data
  const listed = all?.find((c) => c.id === clientId)
  const archived = useQuery({ ...clientQuery(id, clientId), enabled: !!all && !listed }).data
  const name = (listed ?? archived)?.name ?? ''
  return (
    <span className="inline-flex min-w-0 items-center gap-1.5">
      <Avatar text={initials(name)} className="size-5! rounded-[4px]! text-[0.5625rem]!" />
      <span className="truncate">{name}</span>
    </span>
  )
}
