import { createRootRoute, createRoute, createRouter, lazyRouteComponent, Outlet, redirect } from '@tanstack/react-router'
import { CAMPAIGN_STATUS, type Campaign } from './lib/campaigns'
import { REVIEW, STAGES, type Clip, type Source } from './lib/content'
import { POST_STATUS, type PostStatus } from './lib/posts'
import { meQuery, workspaceQuery, workspacesQuery } from './lib/session'
import { PLATFORM, type Platform } from './lib/social'
import { queryClient } from './lib/query'
import { Shell } from './shell/Shell'
import { ButtonLink } from './ui/ButtonLink'
import { Failure, Skeleton } from './ui/Page'
import { Toasts } from './ui/toast'

const root = createRootRoute({
  component: () => (
    <>
      <Outlet />
      <Toasts />
    </>
  ),
  notFoundComponent: () => (
    <main className="grid min-h-dvh place-content-center justify-items-center gap-4 p-6 text-center">
      <h1 className="text-2xl">This page does not exist</h1>
      <p className="text-text-2">The address may be mistyped, or the page was moved.</p>
      <ButtonLink to="/" look="primary">
        Go to ClipForge
      </ButtonLink>
    </main>
  ),
})

/**
 * Where someone goes after signing in: only addresses of our own pages. The refused value has to be overwritten with
 * undefined, because the router keeps whatever this leaves out.
 */
const next = (s: Record<string, unknown>): { next?: string } => ({
  next: typeof s.next === 'string' && /^\/(?![/\\])/.test(s.next) ? s.next : undefined,
})

const index = createRoute({
  getParentRoute: () => root,
  path: '/',
  beforeLoad: async () => {
    if (!(await queryClient.ensureQueryData(meQuery))) throw redirect({ to: '/sign-in' })
    const all = await queryClient.ensureQueryData(workspacesQuery)
    const last = localStorage.getItem('clipforge.workspace')
    const slug = (all.find((o) => o.slug === last) ?? all[0])?.slug
    throw slug ? redirect({ to: '/w/$slug', params: { slug } }) : redirect({ to: '/welcome' })
  },
})

// ---------------------------------------------------------------- before signing in
const door = createRoute({
  getParentRoute: () => root,
  id: 'door',
  component: lazyRouteComponent(() => import('./pages/auth/Door'), 'Door'),
})
const signIn = createRoute({
  getParentRoute: () => door,
  path: '/sign-in',
  validateSearch: next,
  beforeLoad: async ({ search }) => {
    if (await queryClient.ensureQueryData(meQuery)) throw redirect({ href: search.next ?? '/' })
  },
  component: lazyRouteComponent(() => import('./pages/auth/SignIn'), 'SignIn'),
})
const register = createRoute({
  getParentRoute: () => door,
  path: '/register',
  validateSearch: next,
  component: lazyRouteComponent(() => import('./pages/auth/Register'), 'Register'),
})
const verify = createRoute({
  getParentRoute: () => door,
  path: '/verify-email',
  component: lazyRouteComponent(() => import('./pages/auth/VerifyEmail'), 'VerifyEmail'),
})
const forgot = createRoute({
  getParentRoute: () => door,
  path: '/forgot-password',
  component: lazyRouteComponent(() => import('./pages/auth/Passwords'), 'ForgotPassword'),
})
const reset = createRoute({
  getParentRoute: () => door,
  path: '/reset-password',
  component: lazyRouteComponent(() => import('./pages/auth/Passwords'), 'ResetPassword'),
})
const invitation = createRoute({
  getParentRoute: () => door,
  path: '/invitation',
  loader: () => queryClient.ensureQueryData(meQuery),
  component: lazyRouteComponent(() => import('./pages/auth/Invitation'), 'AcceptInvitation'),
})

// ---------------------------------------------------------------- signed in
const inside = createRoute({
  getParentRoute: () => root,
  id: 'inside',
  beforeLoad: async ({ location }) => {
    if (!(await queryClient.ensureQueryData(meQuery))) throw redirect({ to: '/sign-in', search: { next: location.href } })
  },
})
const welcome = createRoute({
  getParentRoute: () => inside,
  path: '/welcome',
  loader: () => queryClient.ensureQueryData(workspacesQuery),
  component: lazyRouteComponent(() => import('./pages/auth/Welcome'), 'Welcome'),
})
const account = createRoute({
  getParentRoute: () => inside,
  path: '/account',
  component: lazyRouteComponent(() => import('./pages/Account'), 'Account'),
})
const found = (s: Record<string, unknown>): { q?: string } => ({ q: s.q === undefined || s.q === '' ? undefined : String(s.q).slice(0, 100) })
const admin = createRoute({
  getParentRoute: () => inside,
  path: '/admin',
  component: lazyRouteComponent(() => import('./pages/admin/Admin'), 'AdminLayout'),
})
const adminOverview = createRoute({
  getParentRoute: () => admin,
  path: '/',
  component: lazyRouteComponent(() => import('./pages/admin/Overview'), 'Overview'),
})
const adminWorkspaces = createRoute({
  getParentRoute: () => admin,
  path: '/workspaces',
  validateSearch: found,
  component: lazyRouteComponent(() => import('./pages/admin/Lists'), 'Workspaces'),
})
const adminPeople = createRoute({
  getParentRoute: () => admin,
  path: '/people',
  validateSearch: found,
  component: lazyRouteComponent(() => import('./pages/admin/Lists'), 'People'),
})
const adminPayments = createRoute({
  getParentRoute: () => admin,
  path: '/payments',
  component: lazyRouteComponent(() => import('./pages/admin/Lists'), 'Payments'),
})
const adminJobs = createRoute({
  getParentRoute: () => admin,
  path: '/jobs',
  component: lazyRouteComponent(() => import('./pages/admin/Lists'), 'Jobs'),
})
const adminLog = createRoute({
  getParentRoute: () => admin,
  path: '/log',
  component: lazyRouteComponent(() => import('./pages/admin/Lists'), 'Log'),
})
const connect = createRoute({
  getParentRoute: () => inside,
  path: '/connect',
  component: lazyRouteComponent(() => import('./pages/clients/Connect'), 'Connect'),
})
const workspace = createRoute({
  getParentRoute: () => inside,
  path: '/w/$slug',
  loader: async ({ params }) => {
    await queryClient.ensureQueryData(workspaceQuery(params.slug))
    localStorage.setItem('clipforge.workspace', params.slug)
  },
  component: Shell,
})
const id = (v: unknown) => (typeof v === 'string' && /^[\da-f-]{36}$/i.test(v) ? v : undefined)
const text = (v: unknown) => (v === undefined || v === '' ? undefined : String(v).slice(0, 100)) // the router reads "2027" as a number
const cursor = (v: unknown) => (typeof v === 'string' && v ? v : undefined)
const one = <T extends string>(v: unknown, of: readonly T[]) => of.find((x) => x === v)

const home = createRoute({
  getParentRoute: () => workspace,
  path: '/',
  validateSearch: (s: Record<string, unknown>): { clip?: string } => ({ clip: id(s.clip) }),
  component: lazyRouteComponent(() => import('./pages/home/Home'), 'Home'),
})

const clients = createRoute({
  getParentRoute: () => workspace,
  path: '/clients',
  validateSearch: (s: Record<string, unknown>): { q?: string; show?: 'archived' } => ({ q: text(s.q), show: one(s.show, ['archived']) }),
  component: lazyRouteComponent(() => import('./pages/clients/Clients'), 'Clients'),
})
const client = createRoute({
  getParentRoute: () => workspace,
  path: '/clients/$clientId',
  component: lazyRouteComponent(() => import('./pages/clients/Client'), 'ClientLayout'),
})
const clientProjects = createRoute({
  getParentRoute: () => client,
  path: '/',
  component: lazyRouteComponent(() => import('./pages/content/Projects'), 'ClientProjects'),
})
const brands = createRoute({
  getParentRoute: () => client,
  path: '/brands',
  component: lazyRouteComponent(() => import('./pages/clients/Brands'), 'Brands'),
})
const clientTeam = createRoute({
  getParentRoute: () => client,
  path: '/team',
  component: lazyRouteComponent(() => import('./pages/clients/Client'), 'ClientTeam'),
})
const clientAccounts = createRoute({
  getParentRoute: () => client,
  path: '/accounts',
  component: lazyRouteComponent(() => import('./pages/clients/Accounts'), 'ClientAccounts'),
})
const clientSettings = createRoute({
  getParentRoute: () => client,
  path: '/settings',
  component: lazyRouteComponent(() => import('./pages/clients/Client'), 'ClientSettings'),
})
const brand = createRoute({
  getParentRoute: () => workspace,
  path: '/clients/$clientId/brands/$brandId',
  component: lazyRouteComponent(() => import('./pages/clients/Brand'), 'BrandPage'),
})

const clientCampaigns = createRoute({
  getParentRoute: () => client,
  path: '/campaigns',
  component: lazyRouteComponent(() => import('./pages/campaigns/Campaigns'), 'ClientCampaigns'),
})

type CampaignSearch = { client?: string; status?: Campaign['status']; q?: string; after?: string }
const campaigns = createRoute({
  getParentRoute: () => workspace,
  path: '/campaigns',
  validateSearch: (s: Record<string, unknown>): CampaignSearch => ({
    client: id(s.client), status: one(s.status, Object.keys(CAMPAIGN_STATUS) as Campaign['status'][]), q: text(s.q), after: cursor(s.after),
  }),
  component: lazyRouteComponent(() => import('./pages/campaigns/Campaigns'), 'Campaigns'),
})
const campaign = createRoute({
  getParentRoute: () => workspace,
  path: '/campaigns/$campaignId',
  component: lazyRouteComponent(() => import('./pages/campaigns/Campaign'), 'CampaignPage'),
})
const work = createRoute({
  getParentRoute: () => workspace,
  path: '/work',
  validateSearch: (s: Record<string, unknown>): { clip?: string } => ({ clip: id(s.clip) }),
  component: lazyRouteComponent(() => import('./pages/work/MyWork'), 'MyWork'),
})

type ProjectSearch = { view?: 'board'; client?: string; stage?: keyof typeof STAGES; q?: string; after?: string }
const projects = createRoute({
  getParentRoute: () => workspace,
  path: '/projects',
  validateSearch: (s: Record<string, unknown>): ProjectSearch => ({
    view: one(s.view, ['board']),
    client: id(s.client), stage: one(s.stage, Object.keys(STAGES) as (keyof typeof STAGES)[]), q: text(s.q), after: cursor(s.after),
  }),
  component: lazyRouteComponent(() => import('./pages/content/Projects'), 'Projects'),
})
const project = createRoute({
  getParentRoute: () => workspace,
  path: '/projects/$projectId',
  validateSearch: (s: Record<string, unknown>): { clip?: string; after?: string } => ({ clip: id(s.clip), after: cursor(s.after) }),
  component: lazyRouteComponent(() => import('./pages/content/Project'), 'ProjectPage'),
})
const live = createRoute({
  getParentRoute: () => workspace,
  path: '/projects/$projectId/live/$sourceId',
  component: lazyRouteComponent(() => import('./pages/content/Live'), 'LivePage'),
})
type LibrarySearch = { show?: 'videos'; client?: string; status?: Clip['render_status'] | Clip['review_status'] | Source['status']; day?: string; q?: string; after?: string; clip?: string }
const library = createRoute({
  getParentRoute: () => workspace,
  path: '/library',
  validateSearch: (s: Record<string, unknown>): LibrarySearch => ({
    show: one(s.show, ['videos']), client: id(s.client), status: one(s.status, ['queued', 'rendering', 'ready', 'failed', 'pending', 'processing', 'expired', ...(Object.keys(REVIEW) as Clip['review_status'][])]),
    day: typeof s.day === 'string' && /^\d{4}-\d\d-\d\d$/.test(s.day) ? s.day : undefined,
    q: text(s.q), after: cursor(s.after), clip: id(s.clip),
  }),
  component: lazyRouteComponent(() => import('./pages/content/Library'), 'Library'),
})
const clipEditor = createRoute({
  getParentRoute: () => workspace,
  path: '/clips/$clipId/edit',
  component: lazyRouteComponent(() => import('./pages/editor/Editor'), 'EditorPage'),
})
const texts = createRoute({
  getParentRoute: () => workspace,
  path: '/clips/$clipId/texts',
  component: lazyRouteComponent(() => import('./pages/texts/Texts'), 'TextsPage'),
})
const number = (v: unknown) => (Number.isInteger(Number(v)) && Number(v) > 0 ? Number(v) : undefined)
const review = createRoute({
  getParentRoute: () => workspace,
  path: '/clips/$clipId/review',
  validateSearch: (s: Record<string, unknown>): { version?: number; compare?: number } => ({ version: number(s.version), compare: number(s.compare) }),
  component: lazyRouteComponent(() => import('./pages/review/Review'), 'ReviewPage'),
})
const clientReview = createRoute({
  getParentRoute: () => workspace,
  path: '/review',
  component: lazyRouteComponent(() => import('./pages/client/ClientReview'), 'ClientReview'),
})
const notices = createRoute({
  getParentRoute: () => workspace,
  path: '/notifications',
  component: lazyRouteComponent(() => import('./pages/notices/Choices'), 'Choices'),
})
export type CalendarSearch = { view?: 'week' | 'list'; day?: string; client?: string; campaign?: string; platform?: Platform; status?: PostStatus; post?: string }
const calendar = createRoute({
  getParentRoute: () => workspace,
  path: '/calendar',
  validateSearch: (s: Record<string, unknown>): CalendarSearch => ({
    view: one(s.view, ['week', 'list']), day: typeof s.day === 'string' && /^20\d\d-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.test(s.day) ? s.day : undefined,
    client: id(s.client), campaign: id(s.campaign), platform: one(s.platform, Object.keys(PLATFORM) as Platform[]), status: one(s.status, Object.keys(POST_STATUS) as PostStatus[]), post: id(s.post),
  }),
  component: lazyRouteComponent(() => import('./pages/calendar/Calendar'), 'Calendar'),
})
const analytics = createRoute({
  getParentRoute: () => workspace,
  path: '/analytics',
  validateSearch: (s: Record<string, unknown>): { client?: string; days?: number } => ({ client: id(s.client), days: [7, 30, 90, 366].find((d) => d === Number(s.days)) }),
  component: lazyRouteComponent(() => import('./pages/analytics/Analytics'), 'Analytics'),
})
const clientAnalytics = createRoute({
  getParentRoute: () => client,
  path: '/analytics',
  component: lazyRouteComponent(() => import('./pages/analytics/Analytics'), 'ClientAnalytics'),
})
const reports = createRoute({
  getParentRoute: () => workspace,
  path: '/reports',
  validateSearch: (s: Record<string, unknown>): { client?: string; after?: string } => ({ client: id(s.client), after: cursor(s.after) }),
  component: lazyRouteComponent(() => import('./pages/reports/Reports'), 'Reports'),
})
const report = createRoute({
  getParentRoute: () => workspace,
  path: '/reports/$reportId',
  component: lazyRouteComponent(() => import('./pages/reports/Report'), 'Report'),
})
type ApprovalSearch = { show?: 'ready' | 'client'; client?: string; after?: string }
const approvals = createRoute({
  getParentRoute: () => workspace,
  path: '/approvals',
  validateSearch: (s: Record<string, unknown>): ApprovalSearch => ({ show: one(s.show, ['ready', 'client']), client: id(s.client), after: cursor(s.after) }),
  component: lazyRouteComponent(() => import('./pages/review/Approvals'), 'Approvals'),
})

const team = createRoute({
  getParentRoute: () => workspace,
  path: '/team',
  component: lazyRouteComponent(() => import('./pages/team/Team'), 'TeamLayout'),
})
const members = createRoute({
  getParentRoute: () => team,
  path: '/',
  component: lazyRouteComponent(() => import('./pages/team/Members'), 'Members'),
})
const roles = createRoute({
  getParentRoute: () => team,
  path: '/roles',
  component: lazyRouteComponent(() => import('./pages/team/Roles'), 'Roles'),
})

const settings = createRoute({
  getParentRoute: () => workspace,
  path: '/settings',
  component: lazyRouteComponent(() => import('./pages/settings/Settings'), 'SettingsLayout'),
})
const general = createRoute({
  getParentRoute: () => settings,
  path: '/',
  component: lazyRouteComponent(() => import('./pages/settings/General'), 'General'),
})
const ai = createRoute({
  getParentRoute: () => settings,
  path: '/ai',
  component: lazyRouteComponent(() => import('./pages/settings/Ai'), 'Ai'),
})
const usage = createRoute({
  getParentRoute: () => settings,
  path: '/usage',
  component: lazyRouteComponent(() => import('./pages/settings/Usage'), 'Usage'),
})
const billing = createRoute({
  getParentRoute: () => settings,
  path: '/billing',
  component: lazyRouteComponent(() => import('./pages/settings/Billing'), 'BillingPage'),
})
const data = createRoute({
  getParentRoute: () => settings,
  path: '/data',
  component: lazyRouteComponent(() => import('./pages/settings/Data'), 'Data'),
})
const activity = createRoute({
  getParentRoute: () => settings,
  path: '/activity',
  component: lazyRouteComponent(() => import('./pages/settings/Activity'), 'Activity'),
})

export const router = createRouter({
  routeTree: root.addChildren([
    index,
    door.addChildren([signIn, register, verify, forgot, reset, invitation]),
    inside.addChildren([
      welcome,
      account,
      connect,
      admin.addChildren([adminOverview, adminWorkspaces, adminPeople, adminPayments, adminJobs, adminLog]),
      workspace.addChildren([
        home,
        clients,
        client.addChildren([clientProjects, clientCampaigns, clientAnalytics, brands, clientAccounts, clientTeam, clientSettings]),
        brand,
        work,
        campaigns,
        campaign,
        projects,
        project,
        live,
        library,
        clipEditor,
        texts,
        review,
        approvals,
        calendar,
        analytics,
        reports,
        report,
        clientReview,
        notices,
        team.addChildren([members, roles]),
        settings.addChildren([general, ai, usage, billing, data, activity]),
      ]),
    ]),
  ]),
  defaultPreload: 'intent',
  scrollRestoration: true,
  defaultPendingComponent: () => <Skeleton />,
  defaultErrorComponent: ({ error, reset }) => (
    <div className="p-6">
      <Failure
        error={error}
        retry={() => {
          reset()
          void router.invalidate()
        }}
      />
    </div>
  ),
})

declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router
  }
}
