import { useMutation } from '@tanstack/react-query'
import { Navigate } from '@tanstack/react-router'
import { api, get } from '@/api/client'
import { queryClient } from '@/lib/query'
import { useWorkspace, workspaceQuery, workspacesQuery } from '@/lib/session'
import { Button } from '@/ui/Button'
import { fieldError, FormError, TextField, values } from '@/ui/Field'
import { Panel } from '@/ui/Page'
import { toast } from '@/ui/toast'
import { ZoneSelect } from '@/ui/ZoneSelect'

export function General() {
  const { org, id, slug, can } = useWorkspace()
  const save = useMutation({
    mutationFn: (v: Record<string, string>) =>
      get(api.PATCH('/api/v1/orgs/{org_id}', {
        params: { path: { org_id: id } },
        body: { name: v.name, timezone: v.timezone, retention_days: Number(v.days) },
      })),
    onSuccess: (org) => {
      queryClient.setQueryData(workspaceQuery(slug).queryKey, org)
      void queryClient.invalidateQueries({ queryKey: workspacesQuery.queryKey })
      toast.ok('Saved.')
    },
  })
  // Settings opens here, but some roles may see only one of the other tabs
  if (!can('org.manage')) return <Navigate to={can('billing.manage') ? '/w/$slug/settings/usage' : '/w/$slug/settings/activity'} params={{ slug }} replace />
  return (
    <Panel title="Workspace">
      <form
        className="grid max-w-md gap-5"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(values(e.currentTarget))
        }}
      >
        <TextField label="Agency name" name="name" defaultValue={org.name} maxLength={80} required error={fieldError(save.error, 'name')} />
        <ZoneSelect label="Time zone" name="timezone" defaultValue={org.timezone} />
        <TextField
          label="Keep uploaded videos for (days)"
          name="days"
          type="number"
          min={1}
          max={3650}
          defaultValue={org.retention_days}
          required
          hint="After that the original is deleted. Finished clips stay until you delete them."
          error={fieldError(save.error, 'retention_days')}
        />
        <FormError error={save.error} shown={['name', 'retention_days']} />
        <Button type="submit" look="primary" busy={save.isPending} className="justify-self-start">
          Save
        </Button>
      </form>
    </Panel>
  )
}
