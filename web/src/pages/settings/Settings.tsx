import { Outlet } from '@tanstack/react-router'
import { useWorkspace } from '@/lib/session'
import { Page } from '@/ui/Page'
import { Tabs, type Tab } from '@/ui/Tabs'

export function SettingsLayout() {
  const { org, can } = useWorkspace()
  const tabs: (Tab | false)[] = [
    can('org.manage') && { label: 'General', to: '/w/$slug/settings', exact: true },
    can('org.manage') && { label: 'AI', to: '/w/$slug/settings/ai' },
    can('org.manage', 'billing.manage') && { label: 'Usage', to: '/w/$slug/settings/usage' },
    can('billing.manage') && { label: 'Billing', to: '/w/$slug/settings/billing' },
    can('org.delete') && { label: 'Your data', to: '/w/$slug/settings/data' },
    can('audit.view') && { label: 'Activity log', to: '/w/$slug/settings/activity' },
  ]
  return (
    <Page title="Settings" about={org.name}>
      <Tabs label="Settings" tabs={tabs.filter((t) => t !== false)} />
      <Outlet />
    </Page>
  )
}
