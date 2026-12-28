import { useMutation, useQuery } from '@tanstack/react-query'
import { Ellipsis, Pause, Play, UserPlus, UserRoundCog, UserRoundX } from 'lucide-react'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { clientsQuery, invitationsQuery, membersQuery, rolesQuery, type Member } from '@/lib/data'
import { ago, date, initials, plural } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useMe, useWorkspace } from '@/lib/session'
import { Button, IconButton } from '@/ui/Button'
import { Confirm, Dialog } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, Select, TextField } from '@/ui/Field'
import { Menu, MenuItem, MenuLine } from '@/ui/Menu'
import { Loaded, Panel } from '@/ui/Page'
import { Avatar, Status } from '@/ui/Status'
import { toast } from '@/ui/toast'

const refresh = (id: string) => queryClient.invalidateQueries({ queryKey: ['org', id] })

function Invite({ onClose }: { onClose: () => void }) {
  const { id, org } = useWorkspace()
  const roles = useQuery(rolesQuery(id)).data ?? []
  const clients = useQuery(clientsQuery(id)).data ?? []
  const [roleId, setRoleId] = useState('')
  const role = roles.find((r) => r.id === roleId) ?? roles.find((r) => r.key === 'editor')
  // Nobody can hand out more than they have. The server checks this too
  const possible = roles.filter((r) => r.is_external || r.permissions.every((p) => org.me.permissions.includes(p)))
  const invite = useMutation({
    mutationFn: (form: FormData) =>
      get(
        api.POST('/api/v1/orgs/{org_id}/invitations', {
          params: { path: { org_id: id } },
          body: { email: String(form.get('email')), role_id: role!.id, client_ids: form.getAll('client').map(String) },
        }),
      ),
    onSuccess: (sent) => {
      void refresh(id)
      toast.ok(`Invitation sent to ${sent.email}.`)
      onClose()
    },
  })
  return (
    <Dialog title="Invite someone" onClose={onClose}>
      <form
        className="grid gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          invite.mutate(new FormData(e.currentTarget))
        }}
      >
        <TextField label="Email" name="email" type="email" required error={fieldError(invite.error, 'email')} />
        <Select label="Role" value={role?.id ?? ''} onChange={(e) => setRoleId(e.target.value)} hint={role && summary(role)}>
          {possible.map((r) => (
            <option key={r.id} value={r.id}>
              {r.name}
            </option>
          ))}
        </Select>
        {role && !role.all_clients && (
          <fieldset className="grid gap-2">
            <legend className="mb-2 font-medium">Clients they work on</legend>
            {clients.length ? (
              <div className="grid max-h-48 gap-2.5 overflow-y-auto rounded-control border border-line p-3">
                {clients.map((c) => (
                  <Checkbox key={c.id} name="client" value={c.id} label={c.name} />
                ))}
              </div>
            ) : (
              <p className="text-text-3">There are no clients yet. You can assign them later.</p>
            )}
          </fieldset>
        )}
        <FormError error={invite.error} shown={['email']} />
        <Button type="submit" look="primary" busy={invite.isPending} disabled={!role}>
          Send invitation
        </Button>
      </form>
    </Dialog>
  )
}

function summary(role: { all_clients: boolean; is_external: boolean }) {
  if (role.is_external) return 'For people at the client. They see only what you send them.'
  return role.all_clients ? 'Sees every client.' : 'Sees only the clients assigned to them.'
}

function ChangeRole({ member, onClose }: { member: Member; onClose: () => void }) {
  const { id } = useWorkspace()
  const roles = useQuery(rolesQuery(id)).data ?? []
  const [roleId, setRoleId] = useState(member.role_id)
  const change = useMutation({
    mutationFn: () =>
      get(api.PATCH('/api/v1/orgs/{org_id}/members/{member_id}', {
        params: { path: { org_id: id, member_id: member.id } }, body: { role_id: roleId },
      })),
    onSuccess: () => {
      void refresh(id)
      void queryClient.invalidateQueries({ queryKey: ['workspace'] })
      onClose()
    },
  })
  return (
    <Dialog title={`Role of ${member.name}`} onClose={onClose}>
      <div className="grid gap-5">
        <Select label="Role" value={roleId} onChange={(e) => setRoleId(e.target.value)}>
          {roles.map((r) => (
            <option key={r.id} value={r.id}>
              {r.name}
            </option>
          ))}
        </Select>
        <FormError error={change.error} />
        <Button look="primary" busy={change.isPending} disabled={roleId === member.role_id} onClick={() => change.mutate()}>
          Save role
        </Button>
      </div>
    </Dialog>
  )
}

function MemberRow({ member, manage, seesAll }: { member: Member; manage: boolean; seesAll: boolean }) {
  const { id, org } = useWorkspace()
  const me = useMe()
  const [open, setOpen] = useState<'role' | 'remove' | null>(null)
  const path = { params: { path: { org_id: id, member_id: member.id } } }
  const suspended = member.status === 'suspended'
  const setStatus = useMutation({
    mutationFn: () => get(api.PATCH('/api/v1/orgs/{org_id}/members/{member_id}', { ...path, body: { status: suspended ? 'active' : 'suspended' } })),
    onSuccess: () => refresh(id),
    onError: toast.bad,
  })
  const remove = useMutation({
    mutationFn: () => get(api.DELETE('/api/v1/orgs/{org_id}/members/{member_id}', path)),
    onSuccess: () => {
      void refresh(id)
      setOpen(null)
      toast.ok(`${member.name} was removed.`)
    },
  })
  return (
    <li className="flex items-center gap-4 px-5 py-3">
      <Avatar text={initials(member.name)} />
      <div className="min-w-0 grow">
        <p className="truncate font-medium">
          {member.name} {member.user_id === me.id && <span className="font-normal text-text-3">(you)</span>}
        </p>
        <p className="truncate text-sm text-text-3">{member.email}</p>
      </div>
      {suspended && <Status tone="off">Suspended</Status>}
      <div className="w-40 shrink-0 max-sm:w-auto max-sm:text-right">
        <p>{member.role}</p>
        <p className="text-sm text-text-3 max-sm:hidden">{seesAll ? 'All clients' : plural(member.client_ids.length, 'client')}</p>
      </div>
      {manage && (
        <Menu trigger={<IconButton icon={Ellipsis} label={`Actions for ${member.name}`} />}>
          <MenuItem icon={UserRoundCog} onSelect={() => setOpen('role')}>
            Change role
          </MenuItem>
          {member.id !== org.me.membership_id && (
            <>
              <MenuItem icon={suspended ? Play : Pause} onSelect={() => setStatus.mutate()}>
                {suspended ? 'Let them in again' : 'Suspend'}
              </MenuItem>
              <MenuLine />
              <MenuItem icon={UserRoundX} danger onSelect={() => setOpen('remove')}>
                Remove
              </MenuItem>
            </>
          )}
        </Menu>
      )}
      {open === 'role' && <ChangeRole member={member} onClose={() => setOpen(null)} />}
      {open === 'remove' && (
        <Confirm title={`Remove ${member.name}?`} action="Remove" busy={remove.isPending} error={remove.error} onConfirm={() => remove.mutate()} onClose={() => setOpen(null)}>
          They lose access to {org.name} right away. Their work stays.
        </Confirm>
      )}
    </li>
  )
}

function Invitations() {
  const { id, org } = useWorkspace()
  const open = useQuery(invitationsQuery(id)).data ?? []
  const roles = useQuery(rolesQuery(id)).data ?? []
  const revoke = useMutation({
    mutationFn: (invitation_id: string) =>
      get(api.DELETE('/api/v1/orgs/{org_id}/invitations/{invitation_id}', { params: { path: { org_id: id, invitation_id } } })),
    onSuccess: () => refresh(id),
    onError: toast.bad,
  })
  if (!open.length) return null
  return (
    <Panel flush title="Open invitations">
      <ul className="divide-y divide-line">
        {open.map((i) => (
          <li key={i.id} className="flex items-center gap-4 px-5 py-3">
            <div className="min-w-0 grow">
              <p className="truncate font-medium">{i.email}</p>
              <p className="text-sm text-text-3">
                {roles.find((r) => r.id === i.role_id)?.name}, sent {ago(i.created_at)}, works until {date(i.expires_at, org.timezone)}
              </p>
            </div>
            <Button look="ghost" busy={revoke.isPending && revoke.variables === i.id} onClick={() => revoke.mutate(i.id)}>
              Withdraw
            </Button>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

export function Members() {
  const { id, can } = useWorkspace()
  const members = useQuery(membersQuery(id))
  const roles = useQuery(rolesQuery(id)).data ?? []
  const [inviting, setInviting] = useState(false)
  const manage = can('members.manage')
  return (
    <div className="grid gap-6">
      <Panel
        flush
        title="People"
        action={
          manage && (
            <Button look="primary" icon={UserPlus} onClick={() => setInviting(true)}>
              Invite
            </Button>
          )
        }
      >
        <Loaded query={members}>
          {(items) => (
            <ul className="divide-y divide-line">
              {items.map((m) => (
                <MemberRow key={m.id} member={m} manage={manage} seesAll={!!roles.find((r) => r.id === m.role_id)?.all_clients} />
              ))}
            </ul>
          )}
        </Loaded>
      </Panel>
      {manage && <Invitations />}
      {inviting && <Invite onClose={() => setInviting(false)} />}
    </div>
  )
}
