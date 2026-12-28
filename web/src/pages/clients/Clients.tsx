import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearch } from '@tanstack/react-router'
import { ArrowRight, Building2, Plus } from 'lucide-react'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { archivedQuery, clientsQuery, type Client } from '@/lib/data'
import { ago, initials, plural } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, TextField } from '@/ui/Field'
import { Choice } from '@/ui/Filter'
import { Empty, Loaded, Page, Panel } from '@/ui/Page'
import { SearchBox } from '@/ui/Search'
import { Avatar, Status } from '@/ui/Status'

export function NewClient({ onClose }: { onClose: () => void }) {
  const { id, slug } = useWorkspace()
  const navigate = useNavigate()
  const create = useMutation({
    mutationFn: (form: FormData) => {
      const text = (name: string) => String(form.get(name) ?? '').trim()
      return get(api.POST('/api/v1/orgs/{org_id}/clients', {
        params: { path: { org_id: id } },
        body: { name: text('name'), company: text('company') || null, website: website(text('website')), rights_attested: form.has('rights') },
      }))
    },
    onSuccess: async (made) => {
      void queryClient.invalidateQueries({ queryKey: ['org', id] })
      await navigate({ to: '/w/$slug/clients/$clientId/brands', params: { slug, clientId: made.id } })
      onClose()
    },
  })
  return (
    <Dialog title="Add a client" onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate(new FormData(e.currentTarget))
        }}
      >
        <TextField label="Client name" name="name" required maxLength={80} error={fieldError(create.error, 'name')} />
        <TextField label="Company" name="company" optional maxLength={200} />
        <TextField label="Website" name="website" optional placeholder="example.com" error={fieldError(create.error, 'website')} />
        <Checkbox name="rights" label="This client allows us to cut and publish their videos" hint="Needed before the first upload. Your name and the time are kept as a record." />
        <FormError error={create.error} shown={['name', 'website']} />
        <Button type="submit" look="primary" busy={create.isPending}>
          Add client
        </Button>
      </form>
    </Dialog>
  )
}

/** People type "example.com". */
export const website = (text: string) => (!text ? null : /^https?:\/\//i.test(text) ? text : `https://${text}`)

function Row({ client }: { client: Client }) {
  const { slug } = useWorkspace()
  return (
    <li>
      <Link to="/w/$slug/clients/$clientId" params={{ slug, clientId: client.id }} className="group flex items-center gap-4 px-5 py-3.5 transition-colors hover:bg-surface-2 focus-visible:outline-offset-[-2px]">
        <Avatar text={initials(client.name)} className="size-10! rounded-control!" />
        <span className="min-w-0 grow">
          <span className="block truncate font-medium">{client.name}</span>
          <span className="block truncate text-sm text-text-3">{client.company || `Added ${ago(client.created_at)}`}</span>
        </span>
        {!client.rights_attested_at && <Status tone="warn" className="max-sm:hidden">Permission missing</Status>}
        {client.status === 'paused' && <Status tone="off">Paused</Status>}
        <ArrowRight size={18} className="shrink-0 text-text-3 transition-transform duration-150 group-hover:translate-x-0.5" aria-hidden />
      </Link>
    </li>
  )
}

export function Clients() {
  const { id, can } = useWorkspace()
  const search = useSearch({ from: '/inside/w/$slug/clients' })
  const navigate = useNavigate({ from: '/w/$slug/clients' })
  const [adding, setAdding] = useState(false)
  const old = search.show === 'archived'
  const current = useQuery({ ...clientsQuery(id), enabled: !old })
  const archived = useQuery({ ...archivedQuery(id), enabled: old })
  const add = can('clients.create') && (
    <Button look="primary" icon={Plus} onClick={() => setAdding(true)}>
      Add client
    </Button>
  )
  return (
    <Page title="Clients" about="Everyone you make videos for. Each client's work stays separate." actions={add}>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox label="Find a client" value={search.q ?? ''} onFind={(q) => void navigate({ search: (s) => ({ ...s, q: q || undefined }), replace: true })} />
        <Choice
          label="Which clients"
          value={old ? 'archived' : 'current'}
          options={[{ value: 'current', label: 'Current' }, { value: 'archived', label: 'Archived' }]}
          onChange={(v) => void navigate({ search: (s) => ({ ...s, show: v === 'archived' ? v : undefined }) })}
        />
      </div>
      <Panel flush>
        <Loaded query={old ? archived : current}>
          {(all) => {
            const q = (search.q ?? '').toLowerCase()
            const found = all.filter((c) => `${c.name} ${c.company ?? ''}`.toLowerCase().includes(q))
            if (!all.length)
              return old ? (
                <Empty icon={Building2} title="No archived clients">Archive a client in its settings when the work has ended.</Empty>
              ) : (
                <Empty icon={Building2} title="No clients yet" action={add}>
                  {can('clients.create') ? 'Add your first client. Then give them a brand and upload a video.' : 'You see a client here as soon as someone assigns you to it.'}
                </Empty>
              )
            if (!found.length) return <Empty icon={Building2} title={`No client matches “${search.q}”`} />
            return (
              <>
                <p className="sr-only" role="status">{plural(found.length, 'client')}</p>
                <ul className="divide-y divide-line">
                  {found.map((c) => (
                    <Row key={c.id} client={c} />
                  ))}
                </ul>
              </>
            )
          }}
        </Loaded>
      </Panel>
      {adding && <NewClient onClose={() => setAdding(false)} />}
    </Page>
  )
}
