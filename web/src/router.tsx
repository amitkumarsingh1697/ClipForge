import { createRootRoute, createRoute, createRouter, lazyRouteComponent, Outlet, redirect } from '@tanstack/react-router'
import { meQuery, workspaceQuery, workspacesQuery } from './lib/session'
import { queryClient } from './lib/query'
import { Shell } from './shell/Shell'
import { ButtonLink } from './ui/Button'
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
const workspace = createRoute({
  getParentRoute: () => inside,
  path: '/w/$slug',
  loader: async ({ params }) => {
    await queryClient.ensureQueryData(workspaceQuery(params.slug))
    localStorage.setItem('clipforge.workspace', params.slug)
  },
  component: Shell,
})
const home = createRoute({
  getParentRoute: () => workspace,
  path: '/',
  component: lazyRouteComponent(() => import('./pages/Home'), 'Home'),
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
      workspace.addChildren([
        home,
        team.addChildren([members, roles]),
        settings.addChildren([general, ai, usage, activity]),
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
