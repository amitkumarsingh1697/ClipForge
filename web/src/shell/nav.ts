import { Building2, CalendarDays, ChartNoAxesColumn, CircleCheckBig, Clapperboard, FileChartColumn, Film, LayoutDashboard, ListChecks, Megaphone, Settings, Users, type LucideIcon } from 'lucide-react'
import type { LinkProps } from '@tanstack/react-router'
import { useWorkspace, type Permission } from '@/lib/session'

export type NavItem = { label: string; to: LinkProps['to']; icon: LucideIcon; needs?: Permission[]; exact?: boolean; phone?: boolean }

/**
 * The order is in docs/DESIGN_SYSTEM.md, section 6. A part of the product is added here when it works, not before.
 */
export const NAV: NavItem[] = [
  { label: 'Dashboard', to: '/w/$slug', icon: LayoutDashboard, exact: true, phone: true },
  { label: 'For your approval', to: '/w/$slug/review', icon: CircleCheckBig, needs: ['review.client'], phone: true },
  { label: 'My work', to: '/w/$slug/work', icon: ListChecks, needs: ['sources.create', 'review.internal'] },
  { label: 'Clients', to: '/w/$slug/clients', icon: Building2, phone: true },
  { label: 'Content Studio', to: '/w/$slug/projects', icon: Clapperboard, needs: ['sources.create', 'review.internal'] },
  { label: 'Video Library', to: '/w/$slug/library', icon: Film, needs: ['sources.create', 'review.internal'], phone: true },
  { label: 'Approvals', to: '/w/$slug/approvals', icon: CircleCheckBig, needs: ['sources.create', 'review.internal'], phone: true },
  { label: 'Calendar', to: '/w/$slug/calendar', icon: CalendarDays, needs: ['sources.create', 'review.internal', 'posts.schedule'] },
  { label: 'Campaigns', to: '/w/$slug/campaigns', icon: Megaphone, needs: ['sources.create', 'review.internal'] },
  { label: 'Analytics', to: '/w/$slug/analytics', icon: ChartNoAxesColumn, needs: ['analytics.view'] },
  { label: 'Reports', to: '/w/$slug/reports', icon: FileChartColumn, needs: ['reports.view'] },
  { label: 'Team', to: '/w/$slug/team', icon: Users, needs: ['members.manage', 'clients.manage'] },
  { label: 'Settings', to: '/w/$slug/settings', icon: Settings, needs: ['org.manage', 'billing.manage', 'audit.view'] },
]

/** What this person may open. */
export function useNav() {
  const { can } = useWorkspace()
  // For people of the client, their approvals are the first page
  return NAV.filter((item) => (item.exact ? !can('review.client') : !item.needs || can(...item.needs)))
}
