import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, Outlet, useNavigate, useParams } from '@tanstack/react-router'
import { ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { api, get, type Schemas } from '@/api/client'
import { clientQuery, membersQuery, rolesQuery, teamQuery } from '@/lib/data'
import { dateTime } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { ClientSwitcher } from '@/shell/ClientSwitcher'
import { Button } from '@/ui/Button'
import { Confirm } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select, TextField, values } from '@/ui/Field'
import { Loaded, Page, Panel, Trail } from '@/ui/Page'
import { Status } from '@/ui/Status'
import { Tabs, type Tab } from '@/ui/Tabs'
import { toast } from '@/ui/toast'
import { ZoneSelect } from '@/ui/ZoneSelect'
import { website } from './Clients'

export function useClientId() {
  return (useParams({ strict: false }) as { clientId: string }).clientId
}

function useChange(clientId: string) {
  const { id } = useWorkspace()
  return useMutation({
    mutationFn: (body: Schemas['ClientPatch']) =>
      get(api.PATCH('/api/v1/orgs/{org_id}/clients/{client_id}', { params: { path: { org_id: id, client_id: clientId } }, body })),
    onSuccess: (client) => {
      queryClient.setQueryData(clientQuery(id, clientId).queryKey, client)
      void queryClient.invalidateQueries({ queryKey: ['org', id, 'clients'] })
    },
  })
}

/** Nothing can be uploaded without it, so it is asked for wherever it is missing. */
export function RightsNotice({ clientId }: { clientId: string }) {
  const { id, can } = useWorkspace()
  const client = useQuery(clientQuery(id, clientId)).data
  const attest = useChange(clientId)
  if (!client || client.rights_attested_at) return null
  return (
    <div className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-panel border border-warning/40 bg-warning/6 px-5 py-3.5">
      <ShieldAlert size={20} className="shrink-0 text-warning" aria-hidden />
      <p className="min-w-60 flex-1">
        <span className="font-medium">Does {client.name} allow you to cut and publish their videos?</span>{' '}
        <span className="text-text-2">{can('clients.manage') ? 'Confirm it before the first upload. Your name and the time are kept.' : 'An account manager has to confirm it before the first upload.'}</span>
      </p>
      {can('clients.manage') && (
        <Button busy={attest.isPending} onClick={() => attest.mutate({ rights_attested: true }, { onError: toast.bad })}>
          Yes, they allow it
        </Button>
      )}
    </div>
  )
}

export function ClientLayout() {
  const { id, slug, can } = useWorkspace()
  const clientId = useClientId()
  const client = useQuery(clientQuery(id, clientId))
  const tabs: (Tab | false)[] = [
    { label: 'Projects', to: '/w/$slug/clients/$clientId', exact: true },
    can('sources.create', 'review.internal') && { label: 'Campaigns', to: '/w/$slug/clients/$clientId/campaigns' },
    can('analytics.view') && { label: 'Analytics', to: '/w/$slug/clients/$clientId/analytics' },
    { label: 'Brands', to: '/w/$slug/clients/$clientId/brands' },
    can('sources.create', 'review.internal', 'accounts.connect') && { label: 'Accounts', to: '/w/$slug/clients/$clientId/accounts' },
    can('clients.manage') && { label: 'Team', to: '/w/$slug/clients/$clientId/team' },
    can('clients.manage') && { label: 'Settings', to: '/w/$slug/clients/$clientId/settings' },
  ]
  return (
    <Loaded query={client}>
      {(c) => (
        <Page
          title={c.name}
          about={c.company}
          above={
            <Trail>
              <Link to="/w/$slug/clients" params={{ slug }}>Clients</Link>
              <span aria-hidden>/</span>
              <span className="ml-1"><ClientSwitcher clientId={clientId} /></span>
              {c.status !== 'active' && <Status tone="off" className="ml-2">{c.status === 'paused' ? 'Paused' : 'Archived'}</Status>}
            </Trail>
          }
        >
          <Tabs label={c.name} tabs={tabs.filter((t) => t !== false)} />
          {c.status !== 'archived' && <RightsNotice clientId={clientId} />}
          <Outlet />
        </Page>
      )}
    </Loaded>
  )
}

export function ClientTeam() {
  const { id } = useWorkspace()
  const clientId = useClientId()
  const members = useQuery(membersQuery(id))
  const roles = useQuery(rolesQuery(id)).data ?? []
  const team = useQuery(teamQuery(id, clientId))
  const save = useMutation({
    mutationFn: (member_ids: string[]) =>
      get(api.PUT('/api/v1/orgs/{org_id}/clients/{client_id}/team', { params: { path: { org_id: id, client_id: clientId } }, body: { member_ids } })),
    onSuccess: (now) => {
      queryClient.setQueryData(teamQuery(id, clientId).queryKey, now.member_ids)
      void queryClient.invalidateQueries({ queryKey: membersQuery(id).queryKey })
      toast.ok('Team saved.')
    },
  })
  return (
    <Panel title="Who works on this client">
      <Loaded query={team}>
        {(assigned) => (
          <Loaded query={members}>
            {(people) => {
              const seesAll = (role_id: string) => roles.find((r) => r.id === role_id)?.all_clients
              const chosen = people.filter((m) => !seesAll(m.role_id))
              const always = people.filter((m) => seesAll(m.role_id))
              return (
                <form
                  className="grid max-w-xl gap-5"
                  onSubmit={(e) => {
                    e.preventDefault()
                    save.mutate(new FormData(e.currentTarget).getAll('member').map(String))
                  }}
                >
                  {chosen.length ? (
                    <fieldset className="grid gap-3">
                      <legend className="sr-only">People</legend>
                      {chosen.map((m) => (
                        <Checkbox key={m.id} name="member" value={m.id} defaultChecked={assigned.includes(m.id)} label={m.name} hint={m.role} />
                      ))}
                    </fieldset>
                  ) : (
                    <p className="text-text-2">Everyone in the workspace can see every client. Invite an editor or an account manager to assign them here.</p>
                  )}
                  {always.length > 0 && chosen.length > 0 && (
                    <p className="text-sm text-text-3">Always have access: {always.map((m) => m.name).join(', ')}.</p>
                  )}
                  <FormError error={save.error} />
                  {chosen.length > 0 && (
                    <Button type="submit" look="primary" busy={save.isPending} className="justify-self-start">
                      Save team
                    </Button>
                  )}
                </form>
              )
            }}
          </Loaded>
        )}
      </Loaded>
    </Panel>
  )
}

export function ClientSettings() {
  const { id, org, slug } = useWorkspace()
  const clientId = useClientId()
  const client = useQuery(clientQuery(id, clientId)).data!
  const save = useChange(clientId)
  const archive = useChange(clientId)
  const policy = useChange(clientId)
  const [asking, setAsking] = useState(false)
  const navigate = useNavigate()
  return (
    <div className="grid gap-6">
      <Panel title="About this client">
        <form
          key={client.updated_at}
          className="grid max-w-md gap-5"
          onSubmit={(e) => {
            e.preventDefault()
            const v = values(e.currentTarget)
            save.mutate(
              { name: v.name, company: v.company || null, website: website(v.website?.trim() ?? ''), timezone: v.timezone, ...(client.status !== 'archived' && { status: v.status as 'active' | 'paused' }) },
              { onSuccess: () => toast.ok('Saved.') },
            )
          }}
        >
          <TextField label="Client name" name="name" defaultValue={client.name} required maxLength={80} error={fieldError(save.error, 'name')} />
          <TextField label="Company" name="company" defaultValue={client.company ?? ''} optional maxLength={200} />
          <TextField label="Website" name="website" defaultValue={client.website ?? ''} optional error={fieldError(save.error, 'website')} />
          <ZoneSelect label="Time zone" name="timezone" defaultValue={client.timezone ?? org.timezone} />
          {client.status !== 'archived' && (
            <Select label="Status" name="status" defaultValue={client.status}>
              <option value="active">Active</option>
              <option value="paused">Paused</option>
            </Select>
          )}
          <FormError error={save.error} shown={['name', 'website']} />
          <Button type="submit" look="primary" busy={save.isPending} className="justify-self-start">
            Save
          </Button>
        </form>
      </Panel>
      <Panel title="Who approves a clip">
        <form
          key={`${client.approval_policy.internal}${client.approval_policy.client}`}
          className="grid max-w-xl gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            const v = values(e.currentTarget)
            policy.mutate({ approval_policy: { internal: !!v.internal, client: !!v.client } }, { onSuccess: () => toast.ok('Saved.') })
          }}
        >
          <Checkbox name="internal" defaultChecked={client.approval_policy.internal} label="A colleague who reviews clips" />
          <Checkbox name="client" defaultChecked={client.approval_policy.client} label="The client" />
          <p className="text-sm text-text-3">Every edit makes a new version, and that one has to be approved again.</p>
          <FormError error={policy.error} />
          <Button type="submit" look="primary" busy={policy.isPending} className="justify-self-start">Save who approves</Button>
        </form>
      </Panel>
      {client.rights_attested_at && (
        <Panel title="Permission to use their videos">
          <p className="text-text-2">Confirmed on {dateTime(client.rights_attested_at, org.timezone)}. The activity log shows by whom.</p>
        </Panel>
      )}
      <Panel title={client.status === 'archived' ? 'Bring this client back' : 'Archive this client'}>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="max-w-xl text-text-2">
            {client.status === 'archived' ? 'They appear in your lists again, and you can upload new videos.' : 'They leave your lists, and nothing new can be uploaded. Their clips and brands stay, and you can bring them back.'}
          </p>
          {client.status === 'archived' ? (
            <Button busy={archive.isPending} onClick={() => archive.mutate({ status: 'active' }, { onError: toast.bad })}>Bring back</Button>
          ) : (
            <Button look="danger" onClick={() => setAsking(true)}>Archive</Button>
          )}
        </div>
      </Panel>
      {asking && (
        <Confirm
          title={`Archive ${client.name}?`}
          action="Archive"
          busy={archive.isPending}
          error={archive.error}
          onClose={() => setAsking(false)}
          onConfirm={() =>
            archive.mutate({ status: 'archived' }, {
              onSuccess: () => {
                setAsking(false)
                toast.ok(`${client.name} was archived.`)
                void navigate({ to: '/w/$slug/clients', params: { slug } })
              },
            })
          }
        >
          You can bring them back at any time.
        </Confirm>
      )}
    </div>
  )
}
