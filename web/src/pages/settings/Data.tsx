import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { Download, PackageOpen } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { ago, date, size } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace, workspacesQuery } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { fieldError, FormError, TextField, values } from '@/ui/Field'
import { Loaded, Panel } from '@/ui/Page'
import { Progress } from '@/ui/Progress'
import { Status } from '@/ui/Status'
import { toast } from '@/ui/toast'

type Export = Schemas['ExportOut']
const busy = (e: Export) => e.status === 'waiting' || e.status === 'running'

function Everything() {
  const { id, org } = useWorkspace()
  const path = { params: { path: { org_id: id } } }
  const key = ['org', id, 'exports']
  const all = useQuery({
    queryKey: key,
    queryFn: async () => (await get(api.GET('/api/v1/orgs/{org_id}/exports', path))).items,
    refetchInterval: (q) => (q.state.data?.some(busy) ? 3000 : false),
  })
  const make = useMutation({
    mutationFn: async () => (await get(api.POST('/api/v1/orgs/{org_id}/exports', path))).items,
    onSuccess: (items) => queryClient.setQueryData(key, items),
    onError: toast.bad,
  })
  const fetchIt = useMutation({
    mutationFn: (export_id: string) => get(api.POST('/api/v1/orgs/{org_id}/exports/{export_id}/link', { params: { path: { org_id: id, export_id } } })),
    onSuccess: ({ url }) => location.assign(url), // the browser saves it, and the page stays
    onError: toast.bad,
  })
  return (
    <Panel title="Download everything" action={<Button icon={PackageOpen} busy={make.isPending} disabled={all.data?.some(busy)} onClick={() => make.mutate()}>Make a download</Button>} flush>
      <p className="border-b border-line px-5 py-4 text-text-2">
        One ZIP with the newest version of every clip, your logos and invoices, and all other data as JSON files. Your original videos are not in it. You are told when it is ready.
      </p>
      <Loaded query={all} rows={1}>
        {(items) =>
          items.length ? (
            <ul aria-label="Downloads" className="divide-y divide-line">
              {items.map((e) => (
                <li key={e.id} className="flex min-h-14 flex-wrap items-center gap-x-4 gap-y-2 px-5 py-2.5">
                  <span className="grow basis-48">
                    Asked for {ago(e.created_at)}
                    {e.expires_at && <span className="block text-sm text-text-3">{e.bytes && `${size(e.bytes)}, `}there until {date(e.expires_at, org.timezone)}</span>}
                  </span>
                  {e.status === 'waiting' && <Status tone="wait">Waiting</Status>}
                  {e.status === 'running' && (
                    <span className="w-48"><Progress label="Progress of the download" share={e.files_total ? e.files_done / e.files_total : 0} /></span>
                  )}
                  {e.status === 'failed' && <Status tone="bad">Did not work</Status>}
                  {e.status === 'ready' && <Button icon={Download} busy={fetchIt.isPending && fetchIt.variables === e.id} onClick={() => fetchIt.mutate(e.id)}>Download</Button>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="p-5 text-text-2">No download yet.</p>
          )
        }
      </Loaded>
    </Panel>
  )
}

function Delete() {
  const { id, org } = useWorkspace()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const remove = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.POST('/api/v1/orgs/{org_id}/deletion', { params: { path: { org_id: id } }, body: { name: v.name!, password: v.password! } })),
    onSuccess: async ({ erased_on }) => {
      toast.ok(`${org.name} was deleted. You can bring it back until ${date(erased_on)}.`)
      await navigate({ to: '/account' })
      queryClient.removeQueries({ queryKey: ['org', id] })
      void queryClient.invalidateQueries({ queryKey: workspacesQuery.queryKey })
    },
  })
  return (
    <Panel title="Delete this workspace">
      <p className="max-w-2xl text-text-2">Nobody can open it any more, links to clips and reports stop working, planned posts are cancelled, and no more payments are taken. For 30 days you can bring it back. Then everything is erased for good.</p>
      <Button look="danger" className="mt-4" onClick={() => setOpen(true)}>Delete workspace</Button>
      {open && (
        <Dialog title={`Delete ${org.name}?`} onClose={() => setOpen(false)}>
          <form
            className="grid gap-5"
            onSubmit={(e) => {
              e.preventDefault()
              remove.mutate(values(e.currentTarget))
            }}
          >
            <p className="text-text-2">Posts that are cancelled now have to be planned again, even if you bring the workspace back.</p>
            <TextField label={`Type “${org.name}”`} name="name" autoComplete="off" required error={fieldError(remove.error, 'name')} />
            <TextField label="Your password" name="password" type="password" autoComplete="current-password" required error={fieldError(remove.error, 'password')} />
            <FormError error={remove.error} shown={['name', 'password']} />
            <Button type="submit" look="danger" busy={remove.isPending}>Delete workspace</Button>
          </form>
        </Dialog>
      )}
    </Panel>
  )
}

export function Data() {
  return (
    <div className="grid gap-6">
      <Everything />
      <Delete />
    </div>
  )
}
