import { Outlet } from '@tanstack/react-router'
import { useWorkspace } from '@/lib/session'
import { Page } from '@/ui/Page'
import { Tabs } from '@/ui/Tabs'

export function TeamLayout() {
  const { org } = useWorkspace()
  return (
    <Page title="Team" about={`Who works in ${org.name}, and what they may do.`}>
      <Tabs label="Team" tabs={[{ label: 'People', to: '/w/$slug/team', exact: true }, { label: 'Roles', to: '/w/$slug/team/roles' }]} />
      <Outlet />
    </Page>
  )
}
