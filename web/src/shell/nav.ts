import { LayoutDashboard, Settings, Users, type LucideIcon } from 'lucide-react'
import type { LinkProps } from '@tanstack/react-router'
import type { Permission } from '@/lib/session'

export type NavItem = { label: string; to: LinkProps['to']; icon: LucideIcon; needs?: Permission[]; exact?: boolean; phone?: boolean }

/**
 * The order is in docs/DESIGN_SYSTEM.md, section 6. A part of the product is added here when it works, not before.
 */
export const NAV: NavItem[] = [
  { label: 'Dashboard', to: '/w/$slug', icon: LayoutDashboard, exact: true, phone: true },
  { label: 'Team', to: '/w/$slug/team', icon: Users, needs: ['members.manage', 'clients.manage'], phone: true },
  { label: 'Settings', to: '/w/$slug/settings', icon: Settings, needs: ['org.manage', 'billing.manage', 'audit.view'], phone: true },
]
