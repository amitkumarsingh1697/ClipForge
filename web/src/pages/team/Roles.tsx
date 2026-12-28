import { useMutation, useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { api, get } from '@/api/client'
import { rolesQuery, type Role } from '@/lib/data'
import { plural } from '@/lib/format'
import { queryClient } from '@/lib/query'
import { useWorkspace } from '@/lib/session'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Checkbox, fieldError, FormError, TextField } from '@/ui/Field'
import { Loaded, Panel } from '@/ui/Page'
import { Status } from '@/ui/Status'

/** In words. The list itself is app/modules/workspaces/permissions.py */
const GROUPS: [string, [string, string][]][] = [
  ['Workspace', [
    ['org.manage', 'Change workspace settings and AI providers'], ['members.manage', 'Invite people and change roles'],
    ['audit.view', 'See the activity log'], ['billing.manage', 'Manage the plan'], ['org.delete', 'Delete the workspace'],
  ]],
  ['Clients', [
    ['clients.create', 'Add clients'], ['clients.manage', 'Change clients and their team'],
    ['accounts.connect', 'Connect social accounts'], ['reports.send', 'Send reports'],
  ]],
  ['Content', [
    ['sources.create', 'Add videos and projects'], ['clips.edit', 'Edit clips'], ['clips.render', 'Render clips'],
    ['brands.manage', 'Change brand kits'], ['campaigns.manage', 'Manage campaigns'], ['review.internal', 'Review clips for the agency'],
    ['review.client', 'Approve clips for the client'], ['posts.schedule', 'Schedule posts'], ['posts.publish', 'Publish posts'],
  ]],
  ['Results', [['analytics.view', 'See analytics'], ['reports.view', 'See reports']]],
]
const EXTERNAL = ['review.client', 'analytics.view', 'reports.view']

function RoleForm({ role, onClose }: { role?: Role; onClose: () => void }) {
  const { id, org } = useWorkspace()
  const [external, setExternal] = useState(role?.is_external ?? false)
  // Only what this person has can be given on, and an agency role can't decide for the client
  const offered = (p: string) => (external ? EXTERNAL.includes(p) : p !== 'review.client') && (p === 'review.client' || org.me.permissions.includes(p))
  const save = useMutation({
    mutationFn: (form: FormData) => {
      const body = { name: String(form.get('name')), permissions: form.getAll('permission').map(String), all_clients: form.get('all') === 'on' }
      return get<Role>(
        role
          ? api.PATCH('/api/v1/orgs/{org_id}/roles/{role_id}', { params: { path: { org_id: id, role_id: role.id } }, body })
          : api.POST('/api/v1/orgs/{org_id}/roles', { params: { path: { org_id: id } }, body: { ...body, is_external: external } }),
      )
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: rolesQuery(id).queryKey })
      void queryClient.invalidateQueries({ queryKey: ['workspace'] })
      onClose()
    },
  })
  return (
    <Dialog side title={role ? `Role: ${role.name}` : 'New role'} onClose={onClose}>
      <form
        className="grid gap-6"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(new FormData(e.currentTarget))
        }}
      >
        <TextField label="Name" name="name" defaultValue={role?.name} maxLength={80} required error={fieldError(save.error, 'name')} />
        {!role && (
          <Checkbox label="For people at the client" hint="They see only what you send them." checked={external} onChange={(e) => setExternal(e.target.checked)} />
        )}
        {!external && org.me.all_clients && (
          <Checkbox name="all" label="Sees every client" hint="Otherwise only the clients they are assigned to." defaultChecked={role?.all_clients} />
        )}
        {GROUPS.map(([group, list]) => {
          const shown = list.filter(([p]) => offered(p) || role?.permissions.includes(p))
          if (!shown.length) return null
          return (
            <fieldset key={group} className="grid gap-2.5">
              <legend className="mb-2.5 font-medium">{group}</legend>
              {shown.map(([p, text]) => (
                <Checkbox key={p} name="permission" value={p} label={text} defaultChecked={role?.permissions.includes(p)} />
              ))}
            </fieldset>
          )
        })}
        <FormError error={save.error} shown={['name']} />
        <Button type="submit" look="primary" busy={save.isPending}>
          {role ? 'Save role' : 'Create role'}
        </Button>
      </form>
    </Dialog>
  )
}

export function Roles() {
  const { id, can } = useWorkspace()
  const roles = useQuery(rolesQuery(id))
  const [open, setOpen] = useState<Role | 'new' | null>(null)
  const manage = can('members.manage')
  return (
    <>
      <Panel
        flush
        title="Roles"
        action={
          manage && (
            <Button icon={Plus} onClick={() => setOpen('new')}>
              New role
            </Button>
          )
        }
      >
        <Loaded query={roles}>
          {(items) => (
            <ul className="divide-y divide-line">
              {items.map((r) => (
                <li key={r.id} className="flex items-center gap-4 px-5 py-3">
                  <div className="min-w-0 grow">
                    <p className="font-medium">{r.name}</p>
                    <p className="text-sm text-text-3">
                      {plural(r.permissions.length, 'permission')}, {r.is_external ? 'for people at the client' : r.all_clients ? 'sees every client' : 'sees assigned clients'}
                    </p>
                  </div>
                  {!r.is_system && <Status tone="good">Your own</Status>}
                  {manage && r.key !== 'owner' && (
                    <Button look="ghost" aria-label={`Edit the role ${r.name}`} onClick={() => setOpen(r)}>
                      Edit
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Loaded>
      </Panel>
      {open && <RoleForm role={open === 'new' ? undefined : open} onClose={() => setOpen(null)} />}
    </>
  )
}
